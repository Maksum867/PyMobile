package org.pymobile.app.services;

import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.provider.MediaStore;

/**
 * Android camera availability and photo/video capture helper.
 */
public final class CameraService {
    private CameraService() {}

    public static boolean isAvailable() {
        Activity activity = ServiceBridge.currentActivity();
        if (activity == null) {
            return false;
        }
        PackageManager pm = activity.getPackageManager();
        return pm != null && (
            pm.hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY)
                || pm.hasSystemFeature(PackageManager.FEATURE_CAMERA)
        );
    }

    public static String takePhoto(String facing, String flash, int quality, String saveTo) {
        Activity activity = ServiceBridge.currentActivity();
        if (activity == null || !isAvailable()) {
            return "";
        }
        Intent intent = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
        if ("front".equals(facing)) {
            intent.putExtra("android.intent.extras.CAMERA_FACING", 1);
        }
        if (intent.resolveActivity(activity.getPackageManager()) == null) {
            return "";
        }
        activity.startActivity(intent);
        return "";
    }

    public static String recordVideo(String facing, int maxDurationSeconds, String quality) {
        Activity activity = ServiceBridge.currentActivity();
        if (activity == null || !isAvailable()) {
            return "";
        }
        Intent intent = new Intent(MediaStore.ACTION_VIDEO_CAPTURE);
        if (maxDurationSeconds > 0) {
            intent.putExtra(MediaStore.EXTRA_DURATION_LIMIT, maxDurationSeconds);
        }
        if ("low".equals(quality)) {
            intent.putExtra(MediaStore.EXTRA_VIDEO_QUALITY, 0);
        } else {
            intent.putExtra(MediaStore.EXTRA_VIDEO_QUALITY, 1);
        }
        if (intent.resolveActivity(activity.getPackageManager()) == null) {
            return "";
        }
        activity.startActivity(intent);
        return "";
    }
}
