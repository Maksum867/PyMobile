package org.pymobile.app;

import android.app.Activity;
import android.app.ActivityManager;
import android.content.Intent;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.InputMethodManager;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.TextView;

import org.json.JSONObject;

import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * The launcher activity.
 *
 * Owns the view container and runs the Python interpreter on a background
 * thread. Python pushes widget trees in through {@link #renderTree}; the views
 * are always built and swapped on the UI thread.
 */
public class MainActivity extends Activity {

    private static final String TAG = "pymobile";
    private static MainActivity instance;

    private FrameLayout container;
    private ViewBuilder builder;
    private final Handler ui = new Handler(Looper.getMainLooper());

    /**
     * One entry per permission request, keyed by its request code.
     *
     * A single static latch/flag pair used to be shared by every request, so
     * two overlapping requests (a job and a button handler) overwrote each
     * other's latch and one caller waited the full timeout or read the other
     * permission's answer.
     */
    private static final class PendingPermission {
        final CountDownLatch latch = new CountDownLatch(1);
        volatile boolean granted;
    }

    private static final ConcurrentHashMap<Integer, PendingPermission> pendingPermissions =
            new ConcurrentHashMap<>();
    private static final AtomicInteger nextPermissionRequest = new AtomicInteger(1000);

    /** The last tree rendered, replayed after a density/font-scale change. */
    private String lastJson;
    /** App.name received from Python; config.name remains the manifest fallback. */
    private String appTitle;
    /** Configuration seen last, to tell which parts changed. */
    private Configuration lastConfiguration;
    /** OnBackInvokedCallback on API 33+ (typed Object so older ART never loads it). */
    private Object backCallback;
    /** Whether Python reported a screen to go back to (frame ``can_go_back``). */
    private boolean canGoBack;
    /** Last system light/dark state, sent to Python as a "theme" event. */
    private boolean lastDark;
    /** Whether this Activity has already entered onDestroy(). */
    private volatile boolean destroyed;
    /** Whether Python has been notified that this window is stopped. */
    private boolean windowStopped;
    /** Whether the keyboard is up (a WindowInsets event already reported). */
    private boolean keyboardVisible;

    private static final String STATE_DARK = "pymobile.dark";
    private static final String STATE_CAN_GO_BACK = "pymobile.can_go_back";

    /**
     * Released once the activity reaches the resumed state.
     *
     * Python starts from onCreate and may ask for a permission immediately.
     * requestPermissions() issued before the window is ready is dropped by the
     * system without ever showing a dialog, which looks like an instant denial.
     * Reset on every onCreate() so recreated activities gate properly too.
     */
    private static volatile CountDownLatch resumedLatch = new CountDownLatch(1);

    /** The running activity, or null while it is being recreated. */
    static MainActivity current() {
        return instance;
    }

    private boolean isWindowGone() {
        return destroyed || instance != this || isFinishing() || isDestroyed();
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        CountDownLatch previousLatch = resumedLatch;
        resumedLatch = new CountDownLatch(1);
        if (previousLatch != null) {
            previousLatch.countDown();
        }
        destroyed = false;
        windowStopped = false;
        instance = this;

        container = new FrameLayout(this) {
            @Override
            public android.view.WindowInsets onApplyWindowInsets(android.view.WindowInsets insets) {
                // Applying the padding here (and not returning CONSUMED) keeps
                // the insets flowing to children, so SafeArea still sees them.
                applySystemInsets(insets);
                return super.onApplyWindowInsets(insets);
            }
        };
        container.setBackgroundColor(startupBackground());
        container.setFitsSystemWindows(true);
        setContentView(container);
        // Edge-to-edge is the default on Android 15+ (targetSdk 35 and up):
        // every frame is drawn behind the status and navigation bars, and the
        // keyboard is not accounted for either. The padding below is what keeps
        // content out of both. `adjustResize` makes the window shrink for the
        // IME; without it the keyboard simply covered the focused field.
        getWindow().setSoftInputMode(android.view.WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        builder = new ViewBuilder(this);
        lastConfiguration = new Configuration(getResources().getConfiguration());

        showPlaceholder("Starting Python…");
        lastDark = systemIsDark();
        if (savedInstanceState != null) {
            setCanGoBack(savedInstanceState.getBoolean(STATE_CAN_GO_BACK, false));
        }

        if (PythonRuntime.isRunning()) {
            // The process outlived its Activity (the usual "back, then open
            // again" and a configuration change that is not in configChanges).
            // Python is still alive with the whole application state in it, so
            // the only correct thing to do is hand it the new window — restart
            // it and every counter, screen and job is lost.
            Native.dispatchEvent("", "theme", lastDark ? "dark" : "light");
            Native.dispatchEvent("", "orientation", currentOrientation(lastConfiguration));
            Native.dispatchEvent("", "__lifecycle__", "resume");
            return;
        }

        new Thread(new Runnable() {
            @Override
            public void run() {
                // The entry point comes from the build (assets/pymobile.properties):
                // pymobile.toml may name any module, and optimize = true ships
                // bytecode. Hard-coding "main.py" here made such an APK install
                // fine and then fail with FileNotFoundError on start.
                String entrypoint = PythonRuntime.entrypointFromAssets(getAssets());
                int status = PythonRuntime.run(getApplicationContext(), entrypoint);
                Log.i(TAG, "python exited with " + status);
                if (status != 0) {
                    // The runner reports non-zero for a missing entry point and
                    // for an exception during startup (it used to print the
                    // traceback and return 0, so this placeholder never
                    // appeared and the app looked frozen on "Starting Python…").
                    postPlaceholder("Python exited with code " + status
                            + "\n\nRun `adb logcat -s pymobile.stderr` for details.");
                }
            }
        }, "python-main").start();
    }


    /** Build the tree off the JSON Python sent us and swap it in. */
    void renderTree(final String json) {
        ui.post(new Runnable() {
            @Override
            public void run() {
                if (isWindowGone() || builder == null || container == null) {
                    return;
                }
                try {
                    JSONObject root = new JSONObject(json);
                    String requestedTitle = root.optString("app_title", "");
                    if (!requestedTitle.isEmpty() && !requestedTitle.equals(appTitle)) {
                        appTitle = requestedTitle;
                        setTitle(requestedTitle);
                        if (Build.VERSION.SDK_INT >= 21) {
                            setTaskDescription(new ActivityManager.TaskDescription(
                                    requestedTitle, (Bitmap) null));
                        }
                    }

                    JSONObject chrome = root.optJSONObject("chrome");
                    if (chrome != null) {
                        setCanGoBack(chrome.optBoolean("can_go_back", false));
                    }

                    // Colours are baked into views when they are built, so a
                    // new palette means a rebuild rather than a patch.
                    boolean themeChanged = builder.setTheme(root.optJSONObject("theme"));
                    container.setBackgroundColor(builder.backgroundColor());

                    // The screen is child 0; a snackbar, when shown, floats
                    // above it as the last child and is not part of the tree.
                    View existing = container.getChildCount() >= 1
                            && !builder.isSnackbar(container.getChildAt(0))
                            ? container.getChildAt(0)
                            : null;
                    JSONObject navigation = root.optJSONObject("navigation");
                    boolean screenChanged = navigation != null;
                    if (screenChanged) {
                        // Navigation metadata is a one-frame command; do not
                        // replay the transition after a configuration change.
                        root.remove("navigation");
                        lastJson = root.toString();
                        // Drop generation-scoped scroll serials from retired screens.
                        builder.scrollSerials.clear();
                    } else {
                        lastJson = json;
                    }

                    // A navigation frame is a different screen even when its
                    // root happens to reuse the same generated widget id. Never
                    // patch that tree into the outgoing screen: build it, then
                    // animate the swap. Ordinary state updates still patch in
                    // place and preserve focus/scroll.
                    if (!screenChanged && !themeChanged && existing != null
                            && builder.update(existing, root)) {
                        builder.syncSnackbar(container, root.optJSONObject("snackbar"));
                        return;
                    }

                    EditText focusedInput = !screenChanged && existing != null
                            ? findFocusedEditText(existing)
                            : null;
                    Object focusedTag = focusedInput != null ? focusedInput.getTag() : null;
                    int focusedOrdinal = focusedInput != null
                            ? indexOfEditText(existing, focusedInput)
                            : -1;
                    int selStart = focusedInput != null ? focusedInput.getSelectionStart() : -1;
                    int selEnd = focusedInput != null ? focusedInput.getSelectionEnd() : -1;

                    View view = builder.build(root);
                    // Cancel any earlier transition and discard its outgoing
                    // screen. The latest complete tree always wins.
                    for (int i = container.getChildCount() - 1; i >= 0; i--) {
                        View child = container.getChildAt(i);
                        if (builder.isSnackbar(child) || child == existing) {
                            continue;
                        }
                        child.animate().cancel();
                        container.removeViewAt(i);
                    }
                    FrameLayout.LayoutParams matchParent = new FrameLayout.LayoutParams(
                            ViewGroup.LayoutParams.MATCH_PARENT,
                            ViewGroup.LayoutParams.MATCH_PARENT
                    );
                    if (screenChanged && existing != null) {
                        // Attach first so ViewPropertyAnimator has a window token
                        // and can start on the next frame.
                        container.addView(view, 0, matchParent);
                        if (!animateScreenChange(existing, view, navigation)) {
                            container.removeView(existing);
                        }
                    } else {
                        if (existing != null) {
                            container.removeView(existing);
                        }
                        container.addView(view, 0, matchParent);
                        if (focusedInput != null) {
                            restoreEditTextFocus(view, focusedTag, focusedOrdinal, selStart, selEnd);
                        }
                    }
                    builder.syncSnackbar(container, root.optJSONObject("snackbar"));
                } catch (Exception error) {
                    Log.e(TAG, "render failed", error);
                    showPlaceholder("Render error:\n" + error);
                }
            }
        });
    }

    /**
     * Animate a screen swap requested by ``App(..., transition=...)``.
     * Returns false for disabled/zero-duration transitions so the caller can
     * replace the old view immediately.
     */
    private boolean animateScreenChange(
            final View outgoing, final View incoming, JSONObject navigation) {
        String kind = navigation.optString("type", "none");
        int duration = Math.max(0, Math.min(navigation.optInt("duration_ms", 220), 2000));
        if (duration == 0 || "none".equals(kind)) {
            return false;
        }
        final boolean reverse = navigation.optBoolean("reverse", false);
        outgoing.animate().cancel();
        incoming.animate().cancel();
        incoming.setVisibility(View.VISIBLE);

        if ("slide".equals(kind)) {
            float width = Math.max(1, container.getWidth());
            incoming.setTranslationX(reverse ? -width : width);
            incoming.setAlpha(1f);
            outgoing.setTranslationX(0f);
            incoming.animate().translationX(0f).setDuration(duration).start();
            outgoing.animate().translationX(reverse ? width / 4f : -width / 4f)
                    .setDuration(duration).withEndAction(new Runnable() {
                        @Override
                        public void run() {
                            container.removeView(outgoing);
                            incoming.setTranslationX(0f);
                        }
                    }).start();
            return true;
        }

        if ("fade_through".equals(kind)) {
            // Material's "fade through": the old screen fades out and shrinks
            // slightly, the new one fades in and grows. Two beats, not one
            // cross-fade, which is what makes it read as a change of context.
            int first = Math.max(1, duration / 2);
            incoming.setAlpha(0f);
            incoming.setScaleX(0.92f);
            incoming.setScaleY(0.92f);
            incoming.setVisibility(View.INVISIBLE);
            incoming.setPivotX(incoming.getWidth() / 2f);
            incoming.setPivotY(incoming.getHeight() / 2f);
            outgoing.animate().alpha(0f).scaleX(0.92f).scaleY(0.92f)
                    .setDuration(first).withEndAction(new Runnable() {
                        @Override
                        public void run() {
                            incoming.setVisibility(View.VISIBLE);
                            incoming.animate().alpha(1f).scaleX(1f).scaleY(1f)
                                    .setDuration(duration - first).start();
                            container.removeView(outgoing);
                            outgoing.setAlpha(1f);
                            outgoing.setScaleX(1f);
                            outgoing.setScaleY(1f);
                        }
                    }).start();
            return true;
        }

        if ("slide_up".equals(kind) || "slide_down".equals(kind)) {
            // A detail screen rises from the bottom; going back sends it down.
            float height = Math.max(1, container.getHeight());
            boolean down = "slide_down".equals(kind) || reverse;
            incoming.setTranslationY(down ? -height / 6f : height);
            incoming.setAlpha(1f);
            incoming.animate().translationY(0f).setDuration(duration).start();
            outgoing.animate().alpha(0f).setDuration(duration)
                    .withEndAction(new Runnable() {
                        @Override
                        public void run() {
                            container.removeView(outgoing);
                            incoming.setTranslationY(0f);
                            outgoing.setAlpha(1f);
                        }
                    }).start();
            return true;
        }

        if ("scale".equals(kind)) {
            incoming.setPivotX(incoming.getWidth() / 2f);
            incoming.setPivotY(incoming.getHeight() / 2f);
            incoming.setAlpha(0f);
            incoming.setScaleX(0.96f);
            incoming.setScaleY(0.96f);
            incoming.animate().alpha(1f).scaleX(1f).scaleY(1f).setDuration(duration).start();
            outgoing.animate().alpha(0f).scaleX(1.02f).scaleY(1.02f)
                    .setDuration(duration).withEndAction(new Runnable() {
                        @Override
                        public void run() {
                            container.removeView(outgoing);
                            incoming.setAlpha(1f);
                            incoming.setScaleX(1f);
                            incoming.setScaleY(1f);
                        }
                    }).start();
            return true;
        }

        // Unknown transition names degrade to a fade, not a blank screen.
        incoming.setAlpha(0f);
        incoming.setTranslationX(0f);
        outgoing.animate().alpha(0f).setDuration(duration).withEndAction(new Runnable() {
            @Override
            public void run() {
                container.removeView(outgoing);
                incoming.setAlpha(1f);
            }
        }).start();
        incoming.animate().alpha(1f).setDuration(duration).start();
        return true;
    }

    /** Show a toast on the UI thread. */
    void showToast(final String message, final boolean longer) {
        ui.post(new Runnable() {
            @Override
            public void run() {
                DeviceServices.toast(MainActivity.this, message, longer);
            }
        });
    }

    /** Replace the content with a plain message (startup and error states). */
    /**
     * Keep content inside the system bars and above the keyboard.
     *
     * On API 30+ ``getInsets`` covers status, navigation, cutout and IME in one
     * call; older releases fall back to the deprecated system-window insets,
     * which is why ``SafeArea`` alone used to be the only thing that helped.
     */
    private void applySystemInsets(android.view.WindowInsets insets) {
        int left;
        int top;
        int right;
        int bottom;
        if (Build.VERSION.SDK_INT >= 30) {
            android.graphics.Insets bars = insets.getInsets(
                    android.view.WindowInsets.Type.systemBars()
                            | android.view.WindowInsets.Type.displayCutout());
            android.graphics.Insets ime = insets.getInsets(android.view.WindowInsets.Type.ime());
            left = bars.left;
            top = bars.top;
            right = bars.right;
            bottom = Math.max(bars.bottom, ime.bottom);
        } else {
            left = insets.getSystemWindowInsetLeft();
            top = insets.getSystemWindowInsetTop();
            right = insets.getSystemWindowInsetRight();
            bottom = Math.max(insets.getSystemWindowInsetBottom(), 0);
        }
        if (container.getPaddingLeft() == left && container.getPaddingTop() == top
                && container.getPaddingRight() == right && container.getPaddingBottom() == bottom) {
            return;
        }
        container.setPadding(left, top, right, bottom);
        // The IME is a separate question from the bars: tell Python so a screen
        // can scroll the focused field into view without guessing the height.
        boolean keyboardUp = Build.VERSION.SDK_INT >= 30
                && insets.isVisible(android.view.WindowInsets.Type.ime());
        if (keyboardUp != keyboardVisible) {
            keyboardVisible = keyboardUp;
            Native.dispatchEvent("", "insets", String.valueOf(bottom));
        }
    }

    /** Light or dark, following the system: no white flash in dark mode. */
    private boolean systemIsDark() {
        int mode = getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK;
        return mode == Configuration.UI_MODE_NIGHT_YES;
    }

    /** The colour under "Starting Python…", taken from the current system theme. */
    private int startupBackground() {
        return systemIsDark() ? Color.parseColor("#121212") : Color.WHITE;
    }

    /** Placeholder text colour that stays readable in both themes. */
    private int placeholderTextColor() {
        return systemIsDark() ? Color.parseColor("#E0E0E0") : Color.parseColor("#444444");
    }

    private void showPlaceholder(String message) {
        TextView text = new TextView(this);
        text.setText(message);
        text.setTextColor(placeholderTextColor());
        text.setPadding(48, 64, 48, 48);
        container.removeAllViews();
        container.addView(text);
    }

    private void postPlaceholder(final String message) {
        ui.post(new Runnable() {
            @Override
            public void run() {
                if (!isWindowGone() && container != null) {
                    showPlaceholder(message);
                }
            }
        });
    }

    /**
     * Show a permission dialog and block the calling thread until answered.
     *
     * Called from the Python thread, never from the UI thread.
     */
    static boolean requestPermissionBlocking(final Activity activity, final String permission) {
        if (activity == null || activity.isFinishing() || activity.isDestroyed()) {
            return false;
        }
        // The window must be up before a dialog can be shown.
        try {
            if (!resumedLatch.await(10, TimeUnit.SECONDS)) {
                Log.w(TAG, "activity not resumed; permission dialog may be skipped");
            }
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
            return DeviceServices.hasPermission(activity, permission);
        }
        if (activity.isFinishing() || activity.isDestroyed()) {
            return DeviceServices.hasPermission(activity, permission);
        }

        // Request codes must fit in 16 bits; wrap around well below that.
        final int code = 1000 + (nextPermissionRequest.getAndIncrement() % 30000);
        final PendingPermission request = new PendingPermission();
        pendingPermissions.put(code, request);
        new Handler(Looper.getMainLooper()).post(new Runnable() {
            @Override
            public void run() {
                if (activity.isFinishing() || activity.isDestroyed()) {
                    request.latch.countDown();
                    return;
                }
                activity.requestPermissions(new String[]{permission}, code);
            }
        });
        try {
            // A generous cap: if the user never answers we must not hang forever.
            request.latch.await(120, TimeUnit.SECONDS);
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
        } finally {
            pendingPermissions.remove(code);
        }
        return request.granted || DeviceServices.hasPermission(activity, permission);
    }

    @Override
    public void onRequestPermissionsResult(
            int requestCode, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(requestCode, permissions, results);
        PendingPermission request = pendingPermissions.get(requestCode);
        if (request != null) {
            request.granted = results.length > 0
                    && results[0] == android.content.pm.PackageManager.PERMISSION_GRANTED;
            request.latch.countDown();
        }
    }

    /**
     * Density, font scale, locale and layout direction are now handled here
     * (see configChanges in the manifest) instead of letting Android destroy
     * and recreate the activity — which stopped the Python event loop and
     * started the interpreter again, losing the navigation stack and every
     * piece of state that was not saved.
     */
    /**
     * Picker answers arrive here: the file pickers used to have no path back
     * into Python at all, so every "choose a file" flow was a dead end.
     */
    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        MediaServices.onPickResult(requestCode, resultCode, data);
        dispatchOptionalActivityResult(
                "org.pymobile.app.services.CameraService", requestCode, resultCode, data);
        dispatchOptionalActivityResult(
                "org.pymobile.app.services.FileShareService", requestCode, resultCode, data);
    }

    private static void dispatchOptionalActivityResult(
            String className, int requestCode, int resultCode, Intent data) {
        try {
            Class<?> cls = Class.forName(className);
            cls.getMethod("onActivityResult", int.class, int.class, Intent.class)
                    .invoke(null, requestCode, resultCode, data);
        } catch (Throwable ignored) {
        }
    }

    private static void invokeOptionalCancelPending(String className) {
        try {
            Class<?> cls = Class.forName(className);
            cls.getMethod("cancelPending").invoke(null);
        } catch (Throwable ignored) {
        }
    }

    @Override
    public void onConfigurationChanged(Configuration newConfig) {
        super.onConfigurationChanged(newConfig);
        int changes = lastConfiguration == null ? 0xFFFFFFFF : newConfig.diff(lastConfiguration);
        lastConfiguration = new Configuration(newConfig);

        // Cancel any in-flight screen transition when the screen rotates or
        // resizes so a half-translated outgoing view is not left offset at the
        // old window width.
        if ((changes & (ActivityInfoCompat.CONFIG_ORIENTATION
                | ActivityInfoCompat.CONFIG_SCREEN_SIZE
                | ActivityInfoCompat.CONFIG_SMALLEST_SCREEN_SIZE
                | ActivityInfoCompat.CONFIG_SCREEN_LAYOUT)) != 0) {
            settleActiveTransitions();
            if (PythonRuntime.isRunning()) {
                Native.dispatchEvent("", "orientation", currentOrientation(newConfig));
            }
        }
        // dp/sp sizes are computed when views are built: rebuild at the new
        // density / font scale (patching would keep the old sizes).
        if ((changes & (ActivityInfoCompat.CONFIG_DENSITY | ActivityInfoCompat.CONFIG_FONT_SCALE)) != 0) {
            if (builder != null) {
                builder.dispose();
            }
            builder = new ViewBuilder(this);
            if (lastJson != null) {
                container.removeAllViews();
                renderTree(lastJson);
            }
        }
        // Tell Python about a new system language; apps that follow the
        // device language switch their translations on "app:locale".
        if ((changes & ActivityInfoCompat.CONFIG_LOCALE) != 0) {
            Native.dispatchEvent("", "locale", currentLanguage(newConfig));
        }
        // uiMode is in configChanges, so the activity survives a light/dark
        // switch — which used to mean Python never heard about it at all and
        // the app stayed light inside a dark system.
        if ((changes & ActivityInfoCompat.CONFIG_UI_MODE) != 0) {
            lastDark = systemIsDark();
            container.setBackgroundColor(startupBackground());
            Native.dispatchEvent("", "theme", lastDark ? "dark" : "light");
        }
    }

    private static String currentOrientation(Configuration config) {
        return config != null && config.orientation == Configuration.ORIENTATION_LANDSCAPE
                ? "landscape"
                : "portrait";
    }

    /** Stop running transition animations and remove stale outgoing screen views. */
    private void settleActiveTransitions() {
        if (container == null || builder == null) {
            return;
        }
        View primary = null;
        for (int i = 0; i < container.getChildCount(); i++) {
            View child = container.getChildAt(i);
            if (!builder.isSnackbar(child)) {
                primary = child;
                break;
            }
        }
        for (int i = container.getChildCount() - 1; i >= 0; i--) {
            View child = container.getChildAt(i);
            if (builder.isSnackbar(child)) {
                continue;
            }
            child.animate().cancel();
            if (child == primary) {
                child.setVisibility(View.VISIBLE);
                child.setTranslationX(0f);
                child.setTranslationY(0f);
                child.setAlpha(1f);
                child.setScaleX(1f);
                child.setScaleY(1f);
            } else {
                container.removeViewAt(i);
            }
        }
    }

    private void syncSystemThemeIfChanged() {
        boolean dark = systemIsDark();
        if (dark != lastDark) {
            lastDark = dark;
            if (PythonRuntime.isRunning()) {
                Native.dispatchEvent("", "theme", dark ? "dark" : "light");
            }
        }
    }

    @SuppressWarnings("deprecation")
    private static String currentLanguage(Configuration config) {
        java.util.Locale locale = Build.VERSION.SDK_INT >= 24
                ? config.getLocales().get(0)
                : config.locale;
        return locale == null ? "" : locale.toLanguageTag();
    }

    /** android.content.pm.ActivityInfo flags used with Configuration.diff(). */
    private static final class ActivityInfoCompat {
        static final int CONFIG_LOCALE = android.content.pm.ActivityInfo.CONFIG_LOCALE;
        static final int CONFIG_DENSITY = android.content.pm.ActivityInfo.CONFIG_DENSITY;
        static final int CONFIG_FONT_SCALE = android.content.pm.ActivityInfo.CONFIG_FONT_SCALE;
        static final int CONFIG_UI_MODE = android.content.pm.ActivityInfo.CONFIG_UI_MODE;
        static final int CONFIG_ORIENTATION = android.content.pm.ActivityInfo.CONFIG_ORIENTATION;
        static final int CONFIG_SCREEN_SIZE = android.content.pm.ActivityInfo.CONFIG_SCREEN_SIZE;
        static final int CONFIG_SMALLEST_SCREEN_SIZE =
                android.content.pm.ActivityInfo.CONFIG_SMALLEST_SCREEN_SIZE;
        static final int CONFIG_SCREEN_LAYOUT =
                android.content.pm.ActivityInfo.CONFIG_SCREEN_LAYOUT;
    }

    @Override
    protected void onStart() {
        super.onStart();
        if (windowStopped && PythonRuntime.isRunning()) {
            windowStopped = false;
            syncSystemThemeIfChanged();
            Native.dispatchEvent("", "__lifecycle__", "resume");
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        resumedLatch.countDown();
        syncSystemThemeIfChanged();
        try {
            Class.forName("org.pymobile.app.services.NfcService")
                    .getMethod("resumeIfListening")
                    .invoke(null);
        } catch (Throwable ignored) {
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        invokeOptionalCancelPending("org.pymobile.app.services.NfcService");
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        outState.putBoolean(STATE_DARK, lastDark);
        outState.putBoolean(STATE_CAN_GO_BACK, canGoBack);
        // On Android 7-8 (API 24-27), onSaveInstanceState precedes onStop:
        // flush tracked widget state early so a background process kill cannot
        // discard unsaved edits.
        if (PythonRuntime.isRunning() && !windowStopped) {
            Native.dispatchEvent("", "__lifecycle__", "save_state");
        }
    }

    @Override
    protected void onStop() {
        super.onStop();
        // Persist state and suppress stale input whenever the app enters the
        // background: Android does not guarantee onDestroy() before killing a
        // stopped process.
        if (PythonRuntime.isRunning() && !windowStopped) {
            windowStopped = true;
            PythonRuntime.stopForRecreate();
        }
    }

    /**
     * Route back gestures into Python.
     *
     * onBackPressed() is deprecated from API 33 and ignored once predictive
     * back is enabled (android:enableOnBackInvokedCallback="true", mandatory
     * with targetSdk 36), so an OnBackInvokedCallback is registered there;
     * older releases keep using onBackPressed().
     *
     * The callback is registered only while the app has a screen to go back to.
     * A permanently registered callback swallows the gesture on the root
     * screen too, so the system's own "leave the app" animation never played
     * and back looked like a no-op. When Python reports ``can_go_back: false``
     * the callback is removed and the platform handles the gesture.
     */
    private void registerBackCallback() {
        if (Build.VERSION.SDK_INT < 33 || backCallback != null) {
            return;
        }
        android.window.OnBackInvokedCallback callback = new android.window.OnBackInvokedCallback() {
            @Override
            public void onBackInvoked() {
                Native.dispatchEvent("", "back", "");
            }
        };
        getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT, callback);
        backCallback = callback;
    }

    /** Register or drop the back callback to match the reported depth. */
    private void setCanGoBack(boolean value) {
        canGoBack = value;
        if (value) {
            registerBackCallback();
        } else if (Build.VERSION.SDK_INT >= 33 && backCallback != null) {
            getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback(
                    (android.window.OnBackInvokedCallback) backCallback);
            backCallback = null;
        }
    }

    @SuppressWarnings("deprecation")
    @Override
    public void onBackPressed() {
        // On the root screen the platform's default (finish the task) is the
        // right answer; intercepting it made back appear to do nothing.
        if (!canGoBack) {
            super.onBackPressed();
            return;
        }
        Native.dispatchEvent("", "back", "");
    }

    /** Finish the activity from the Python thread (arrives via JNI). */
    static void finishApp() {
        final MainActivity activity = instance;
        if (activity != null) {
            activity.runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    activity.finish();
                }
            });
        }
    }

    @Override
    protected void onNewIntent(android.content.Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        // The Python runtime is already running; a tap on a notification (or a
        // re-launch with singleTask) must NOT re-run Python. Forward deep-link
        // URIs to the live event loop instead.
        if (intent != null && PythonRuntime.isRunning()) {
            String data = intent.getDataString();
            if (data != null && !data.isEmpty()) {
                Native.dispatchEvent("", "deep_link", data);
            }
        }
    }

    private static void cancelPendingPermissions() {
        for (Integer code : new java.util.ArrayList<>(pendingPermissions.keySet())) {
            PendingPermission pending = pendingPermissions.remove(code);
            if (pending != null) {
                pending.latch.countDown();
            }
        }
    }

    /**
     * Tear the window down without tearing the interpreter down.
     *
     * This used to stop Python (and the native side then called Py_Finalize),
     * which meant every Activity recreation — back on the root screen, a
     * process that survived in the background, "Don't keep activities", a
     * configuration change outside configChanges — discarded all application
     * state and re-ran the app from main.py.
     *
     * Now the interpreter is told to stop *handling input* for this window and
     * save what it needs (``on_stop`` → ``App.save_state``), and stays alive:
     * the next onCreate() resumes it. ``finishApp()`` (the app's own exit) and
     * a task that leaves the process with nothing to keep are the only cases
     * where Python is not needed any more.
     */
    @Override
    protected void onDestroy() {
        destroyed = true;
        if (Build.VERSION.SDK_INT >= 33 && backCallback != null) {
            getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback(
                    (android.window.OnBackInvokedCallback) backCallback);
            backCallback = null;
        }
        // Drop queued UI-thread runnables that would otherwise hold this
        // destroyed Activity until executed or touch detached views.
        ui.removeCallbacksAndMessages(null);
        if (container != null) {
            for (int i = 0; i < container.getChildCount(); i++) {
                container.getChildAt(i).animate().cancel();
            }
            container.removeAllViews();
        }
        if (builder != null) {
            builder.dispose();
            builder = null;
        }
        cancelPendingPermissions();
        MediaServices.cancelPendingPicks();
        invokeOptionalCancelPending("org.pymobile.app.services.CameraService");
        invokeOptionalCancelPending("org.pymobile.app.services.FileShareService");
        invokeOptionalCancelPending("org.pymobile.app.services.NfcService");
        invokeOptionalCancelPending("org.pymobile.app.services.BiometricService");
        resumedLatch.countDown();
        super.onDestroy();
        if (instance == this) {
            instance = null;
        }
        // Ensure Python always receives a stop signal before the window dies
        // (including on configuration-change recreations if onStop was skipped
        // or racing), while avoiding duplicate stop events after onStop().
        if (!windowStopped && PythonRuntime.isRunning()) {
            windowStopped = true;
            PythonRuntime.stopForRecreate();
        }
    }

    private static EditText findFocusedEditText(View root) {
        if (root instanceof EditText && root.hasFocus()) {
            return (EditText) root;
        }
        if (root instanceof ViewGroup) {
            ViewGroup vg = (ViewGroup) root;
            for (int i = 0; i < vg.getChildCount(); i++) {
                EditText found = findFocusedEditText(vg.getChildAt(i));
                if (found != null) {
                    return found;
                }
            }
        }
        return null;
    }

    private static int indexOfEditText(View root, EditText target) {
        int[] counter = new int[]{0};
        return indexOfEditTextWalk(root, target, counter);
    }

    private static int indexOfEditTextWalk(View node, EditText target, int[] counter) {
        if (node == target) {
            return counter[0];
        }
        if (node instanceof EditText) {
            counter[0]++;
            return -1;
        }
        if (node instanceof ViewGroup) {
            ViewGroup vg = (ViewGroup) node;
            for (int i = 0; i < vg.getChildCount(); i++) {
                int idx = indexOfEditTextWalk(vg.getChildAt(i), target, counter);
                if (idx >= 0) {
                    return idx;
                }
            }
        }
        return -1;
    }

    private static EditText findEditTextByTag(View node, Object tag) {
        if (tag == null) {
            return null;
        }
        if (node instanceof EditText && tag.equals(node.getTag())) {
            return (EditText) node;
        }
        if (node instanceof ViewGroup) {
            ViewGroup vg = (ViewGroup) node;
            for (int i = 0; i < vg.getChildCount(); i++) {
                EditText found = findEditTextByTag(vg.getChildAt(i), tag);
                if (found != null) {
                    return found;
                }
            }
        }
        return null;
    }

    private static EditText findEditTextByOrdinal(View node, int targetOrdinal) {
        if (targetOrdinal < 0) {
            return null;
        }
        int[] counter = new int[]{0};
        return findEditTextByOrdinalWalk(node, targetOrdinal, counter);
    }

    private static EditText findEditTextByOrdinalWalk(
            View node, int targetOrdinal, int[] counter) {
        if (node instanceof EditText) {
            if (counter[0] == targetOrdinal) {
                return (EditText) node;
            }
            counter[0]++;
            return null;
        }
        if (node instanceof ViewGroup) {
            ViewGroup vg = (ViewGroup) node;
            for (int i = 0; i < vg.getChildCount(); i++) {
                EditText found = findEditTextByOrdinalWalk(
                        vg.getChildAt(i), targetOrdinal, counter);
                if (found != null) {
                    return found;
                }
            }
        }
        return null;
    }

    private void restoreEditTextFocus(
            View root, Object tag, int ordinal, final int selStart, final int selEnd) {
        EditText target = findEditTextByTag(root, tag);
        if (target == null) {
            target = findEditTextByOrdinal(root, ordinal);
        }
        if (target == null) {
            return;
        }
        final EditText input = target;
        input.requestFocus();
        int len = input.getText() == null ? 0 : input.getText().length();
        int s = selStart < 0 ? len : Math.max(0, Math.min(selStart, len));
        int e = selEnd < 0 ? s : Math.max(s, Math.min(selEnd, len));
        input.setSelection(s, e);
        input.post(new Runnable() {
            @Override
            public void run() {
                if (isWindowGone() || !input.isAttachedToWindow()) {
                    return;
                }
                if (!input.hasFocus()) {
                    input.requestFocus();
                }
                InputMethodManager imm =
                        (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
                if (imm != null) {
                    imm.showSoftInput(input, InputMethodManager.SHOW_IMPLICIT);
                }
            }
        });
    }
}
