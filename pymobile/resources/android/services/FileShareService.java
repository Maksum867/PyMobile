package org.pymobile.app.services;

import android.app.Activity;
import android.content.ClipData;
import android.content.ContentResolver;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.util.Log;
import java.io.File;
import java.io.FileInputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import org.json.JSONArray;

/**
 * Android Storage Access Framework document export / directory picker and
 * multi-file sharing via {@link PyMobileFileProvider}.
 */
public final class FileShareService {
    private static final String TAG = "pymobile";
    private static final int REQUEST_BASE = 4600;
    private static final AtomicInteger nextRequest = new AtomicInteger(REQUEST_BASE);
    private static final ConcurrentHashMap<Integer, PendingResult> pending =
        new ConcurrentHashMap<>();

    private static final class PendingResult {
        final CountDownLatch latch = new CountDownLatch(1);
        final File sourceFile;
        final boolean isDirectory;
        volatile String resultUri = "";

        PendingResult(File sourceFile, boolean isDirectory) {
            this.sourceFile = sourceFile;
            this.isDirectory = isDirectory;
        }
    }

    private FileShareService() {}

    /**
     * Open the Android share sheet for one or more local files using
     * {@code content://} URIs backed by {@link PyMobileFileProvider}.
     */
    public static boolean shareFiles(
        Context ctx,
        String pathsJson,
        String mimeType,
        String text,
        String subject
    ) {
        if (ctx == null || pathsJson == null || pathsJson.trim().isEmpty()) {
            return false;
        }
        try {
            JSONArray arr = new JSONArray(pathsJson);
            ArrayList<Uri> uris = new ArrayList<>();
            List<String> detectedMimes = new ArrayList<>();
            for (int i = 0; i < arr.length(); i++) {
                String p = arr.optString(i, "").trim();
                if (p.isEmpty()) {
                    continue;
                }
                File file = new File(p);
                if (!file.isFile()) {
                    Log.w(TAG, "shareFiles: missing file " + p);
                    return false;
                }
                uris.add(PyMobileFileProvider.shareableUri(ctx, file));
                detectedMimes.add(PyMobileFileProvider.guessMimeType(file, mimeType));
            }
            if (uris.isEmpty()) {
                return false;
            }
            String resolvedMime = resolveCommonMime(mimeType, detectedMimes);
            Intent send;
            if (uris.size() == 1) {
                send = new Intent(Intent.ACTION_SEND);
                send.putExtra(Intent.EXTRA_STREAM, uris.get(0));
            } else {
                send = new Intent(Intent.ACTION_SEND_MULTIPLE);
                send.putParcelableArrayListExtra(Intent.EXTRA_STREAM, uris);
            }
            send.setType(resolvedMime);
            send.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            ClipData clip = ClipData.newUri(ctx.getContentResolver(), "shared", uris.get(0));
            for (int i = 1; i < uris.size(); i++) {
                clip.addItem(new ClipData.Item(uris.get(i)));
            }
            send.setClipData(clip);
            if (text != null && !text.isEmpty()) {
                send.putExtra(Intent.EXTRA_TEXT, text);
            }
            if (subject != null && !subject.isEmpty()) {
                send.putExtra(Intent.EXTRA_SUBJECT, subject);
            }
            Intent chooser = Intent.createChooser(send, subject == null || subject.isEmpty() ? null : subject);
            chooser.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            if (!(ctx instanceof Activity)) {
                chooser.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            }
            ctx.startActivity(chooser);
            return true;
        } catch (Throwable err) {
            Log.w(TAG, "shareFiles failed", err);
            return false;
        }
    }

    /**
     * Ask the user where to save a document ({@code ACTION_CREATE_DOCUMENT})
     * and write the bytes of {@code sourcePath} to the chosen URI.
     */
    public static String saveFile(
        Context ctx,
        String sourcePath,
        String suggestedName,
        String mimeType
    ) {
        final Activity activity = ctx instanceof Activity ? (Activity) ctx : ServiceBridge.currentActivity();
        if (activity == null || activity.isFinishing() || activity.isDestroyed()) {
            return "";
        }
        if (sourcePath == null || sourcePath.trim().isEmpty()) {
            return "";
        }
        File src = new File(sourcePath);
        if (!src.isFile()) {
            return "";
        }
        final String name = (suggestedName == null || suggestedName.trim().isEmpty())
            ? src.getName()
            : suggestedName.trim();
        final String mime = PyMobileFileProvider.guessMimeType(src, mimeType);
        final int code = REQUEST_BASE + (nextRequest.getAndIncrement() % 200);
        final PendingResult req = new PendingResult(src, false);
        pending.put(code, req);

        final Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType(mime);
        intent.putExtra(Intent.EXTRA_TITLE, name);

        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    activity.startActivityForResult(intent, code);
                } catch (Throwable err) {
                    Log.w(TAG, "saveFile launch failed", err);
                    req.latch.countDown();
                }
            }
        });

        try {
            req.latch.await(180, TimeUnit.SECONDS);
        } catch (InterruptedException err) {
            Thread.currentThread().interrupt();
        } finally {
            pending.remove(code);
        }
        return req.resultUri;
    }

    /**
     * Ask the user to select a directory via Storage Access Framework
     * ({@code ACTION_OPEN_DOCUMENT_TREE}) and return its tree URI string.
     */
    public static String pickDirectory(Context ctx) {
        final Activity activity = ctx instanceof Activity ? (Activity) ctx : ServiceBridge.currentActivity();
        if (activity == null || activity.isFinishing() || activity.isDestroyed()) {
            return "";
        }
        final int code = REQUEST_BASE + (nextRequest.getAndIncrement() % 200);
        final PendingResult req = new PendingResult(null, true);
        pending.put(code, req);

        final Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE);
        intent.addFlags(
            Intent.FLAG_GRANT_READ_URI_PERMISSION
                | Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION
        );

        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    activity.startActivityForResult(intent, code);
                } catch (Throwable err) {
                    Log.w(TAG, "pickDirectory launch failed", err);
                    req.latch.countDown();
                }
            }
        });

        try {
            req.latch.await(180, TimeUnit.SECONDS);
        } catch (InterruptedException err) {
            Thread.currentThread().interrupt();
        } finally {
            pending.remove(code);
        }
        return req.resultUri;
    }

    /** Forwarded from {@code MainActivity.onActivityResult}. */
    public static void onActivityResult(int requestCode, int resultCode, Intent data) {
        PendingResult req = pending.get(requestCode);
        if (req == null) {
            return;
        }
        try {
            Activity activity = ServiceBridge.currentActivity();
            if (resultCode == Activity.RESULT_OK && data != null && data.getData() != null && activity != null) {
                Uri uri = data.getData();
                if (req.isDirectory) {
                    int flags = data.getFlags()
                        & (Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
                    try {
                        activity.getContentResolver().takePersistableUriPermission(uri, flags);
                    } catch (SecurityException ignored) {
                        // Some document providers do not grant persistable access.
                    }
                    req.resultUri = uri.toString();
                } else if (req.sourceFile != null && req.sourceFile.isFile()) {
                    ContentResolver resolver = activity.getContentResolver();
                    try (InputStream in = new FileInputStream(req.sourceFile);
                         OutputStream out = resolver.openOutputStream(uri, "w")) {
                        if (out != null) {
                            byte[] buf = new byte[16384];
                            int n;
                            while ((n = in.read(buf)) >= 0) {
                                if (n > 0) {
                                    out.write(buf, 0, n);
                                }
                            }
                            out.flush();
                            req.resultUri = uri.toString();
                        }
                    }
                }
            }
        } catch (Throwable err) {
            Log.w(TAG, "FileShareService.onActivityResult failed", err);
        } finally {
            req.latch.countDown();
        }
    }

    /** Release blocked callers when the hosting Activity is destroyed. */
    public static void cancelPending() {
        for (Integer code : new ArrayList<>(pending.keySet())) {
            PendingResult req = pending.remove(code);
            if (req != null) {
                req.latch.countDown();
            }
        }
    }

    private static String resolveCommonMime(String explicit, List<String> detected) {
        if (explicit != null && !explicit.trim().isEmpty()) {
            return explicit.trim();
        }
        if (detected.isEmpty()) {
            return "*/*";
        }
        String first = detected.get(0);
        boolean allExact = true;
        String firstMajor = first.contains("/") ? first.substring(0, first.indexOf('/')) : "";
        boolean allSameMajor = !firstMajor.isEmpty();
        for (int i = 1; i < detected.size(); i++) {
            String current = detected.get(i);
            if (!first.equals(current)) {
                allExact = false;
            }
            if (!current.startsWith(firstMajor + "/")) {
                allSameMajor = false;
            }
        }
        if (allExact) {
            return first;
        }
        return allSameMajor ? firstMajor + "/*" : "*/*";
    }
}
