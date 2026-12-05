package org.pymobile.app.services;

import android.app.Activity;
import android.app.NotificationManager;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import android.util.Log;
import java.util.Locale;

/**
 * Opens Android system settings screens for the running app (details,
 * notifications, location, Bluetooth, Wi-Fi, NFC, security, battery
 * optimisation, display, sound) and checks notification opt-in status.
 */
public final class AppSettingsService {
    private static final String TAG = "pymobile";

    private AppSettingsService() {}

    public static boolean open(Context ctx, String section) {
        Context target = ctx != null ? ctx : ServiceBridge.currentActivity();
        if (target == null) {
            return false;
        }
        String key = section == null ? "app" : section.trim().toLowerCase(Locale.ROOT);
        Intent intent = buildIntent(target, key);
        if (!(target instanceof Activity)) {
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        }
        try {
            if (intent.resolveActivity(target.getPackageManager()) != null) {
                target.startActivity(intent);
                return true;
            }
            // Fallback to the app's own details page when a specific sub-screen
            // (e.g. NFC on a device without NFC) is unavailable.
            if (!"app".equals(key)) {
                Intent fallback = appDetailsIntent(target);
                if (!(target instanceof Activity)) {
                    fallback.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                }
                if (fallback.resolveActivity(target.getPackageManager()) != null) {
                    target.startActivity(fallback);
                    return true;
                }
            }
            return false;
        } catch (Throwable err) {
            Log.w(TAG, "AppSettingsService.open(" + key + ") failed", err);
            return false;
        }
    }

    public static boolean notificationsEnabled(Context ctx) {
        Context target = ctx != null ? ctx : ServiceBridge.currentActivity();
        if (target == null) {
            return false;
        }
        NotificationManager nm =
            (NotificationManager) target.getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null) {
            return false;
        }
        return Build.VERSION.SDK_INT < 24 || nm.areNotificationsEnabled();
    }

    private static Intent buildIntent(Context ctx, String key) {
        switch (key) {
            case "notifications":
                if (Build.VERSION.SDK_INT >= 26) {
                    Intent i = new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS);
                    i.putExtra(Settings.EXTRA_APP_PACKAGE, ctx.getPackageName());
                    return i;
                }
                return appDetailsIntent(ctx);
            case "location":
                return new Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS);
            case "bluetooth":
                return new Intent(Settings.ACTION_BLUETOOTH_SETTINGS);
            case "wifi":
                return new Intent(Settings.ACTION_WIFI_SETTINGS);
            case "nfc":
                return new Intent(Settings.ACTION_NFC_SETTINGS);
            case "security":
                return new Intent(Settings.ACTION_SECURITY_SETTINGS);
            case "battery":
            case "battery_optimization":
                return new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS);
            case "display":
                return new Intent(Settings.ACTION_DISPLAY_SETTINGS);
            case "sound":
                return new Intent(Settings.ACTION_SOUND_SETTINGS);
            case "app":
            case "details":
            default:
                return appDetailsIntent(ctx);
        }
    }

    private static Intent appDetailsIntent(Context ctx) {
        Intent i = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS);
        i.setData(Uri.fromParts("package", ctx.getPackageName(), null));
        return i;
    }
}
