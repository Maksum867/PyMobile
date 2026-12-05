package org.pymobile.app.services;

import android.app.Activity;
import android.content.ClipData;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.media.MediaMetadataRetriever;
import android.net.Uri;
import android.os.Bundle;
import android.provider.MediaStore;
import android.util.Log;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import org.json.JSONObject;

/**
 * Android camera photo and video capture backed by {@code startActivityForResult}
 * and {@link PyMobileFileProvider} {@code content://} output URIs.
 */
public final class CameraService {
    private static final String TAG = "pymobile";
    private static final int REQUEST_BASE = 4200;
    private static final AtomicInteger nextRequest = new AtomicInteger(REQUEST_BASE);
    private static final ConcurrentHashMap<Integer, PendingCapture> pending =
        new ConcurrentHashMap<>();

    private static final class PendingCapture {
        final CountDownLatch latch = new CountDownLatch(1);
        final boolean isVideo;
        final File outputFile;
        final int quality;
        final String saveTo;
        volatile String resultJson = "";

        PendingCapture(boolean isVideo, File outputFile, int quality, String saveTo) {
            this.isVideo = isVideo;
            this.outputFile = outputFile;
            this.quality = quality;
            this.saveTo = saveTo == null ? "" : saveTo.trim();
        }
    }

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
        final Activity activity = ServiceBridge.currentActivity();
        if (activity == null || activity.isFinishing() || activity.isDestroyed() || !isAvailable()) {
            return "";
        }
        Intent intent = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
        if (intent.resolveActivity(activity.getPackageManager()) == null) {
            return "";
        }
        if ("front".equals(facing)) {
            intent.putExtra("android.intent.extras.CAMERA_FACING", 1);
            intent.putExtra("android.intent.extras.LENS_FACING_FRONT", 1);
            intent.putExtra("android.intent.extra.USE_FRONT_CAMERA", true);
        }
        File outFile;
        try {
            File dir = new File(activity.getCacheDir(), "camera");
            if (!dir.isDirectory() && !dir.mkdirs()) {
                return "";
            }
            outFile = new File(dir, "photo-" + System.currentTimeMillis() + ".jpg");
            Uri outUri = PyMobileFileProvider.uriForFile(activity, outFile);
            intent.putExtra(MediaStore.EXTRA_OUTPUT, outUri);
            intent.setClipData(ClipData.newRawUri("output", outUri));
            intent.addFlags(
                Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION
            );
        } catch (Throwable err) {
            Log.w(TAG, "takePhoto: failed to prepare output URI", err);
            return "";
        }

        int clampedQuality = Math.max(1, Math.min(100, quality));
        final int code = REQUEST_BASE + (nextRequest.getAndIncrement() % 200);
        final PendingCapture capture = new PendingCapture(false, outFile, clampedQuality, saveTo);
        pending.put(code, capture);

        final Intent launch = intent;
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    activity.startActivityForResult(launch, code);
                } catch (Throwable err) {
                    Log.w(TAG, "takePhoto launch failed", err);
                    capture.latch.countDown();
                }
            }
        });

        try {
            capture.latch.await(180, TimeUnit.SECONDS);
        } catch (InterruptedException err) {
            Thread.currentThread().interrupt();
        } finally {
            pending.remove(code);
        }
        return capture.resultJson;
    }

    public static String recordVideo(String facing, int maxDurationSeconds, String quality) {
        final Activity activity = ServiceBridge.currentActivity();
        if (activity == null || activity.isFinishing() || activity.isDestroyed() || !isAvailable()) {
            return "";
        }
        Intent intent = new Intent(MediaStore.ACTION_VIDEO_CAPTURE);
        if (intent.resolveActivity(activity.getPackageManager()) == null) {
            return "";
        }
        if ("front".equals(facing)) {
            intent.putExtra("android.intent.extras.CAMERA_FACING", 1);
            intent.putExtra("android.intent.extras.LENS_FACING_FRONT", 1);
            intent.putExtra("android.intent.extra.USE_FRONT_CAMERA", true);
        }
        if (maxDurationSeconds > 0) {
            intent.putExtra(MediaStore.EXTRA_DURATION_LIMIT, maxDurationSeconds);
        }
        if ("low".equals(quality)) {
            intent.putExtra(MediaStore.EXTRA_VIDEO_QUALITY, 0);
        } else {
            intent.putExtra(MediaStore.EXTRA_VIDEO_QUALITY, 1);
        }
        File outFile;
        try {
            File dir = new File(activity.getCacheDir(), "camera");
            if (!dir.isDirectory() && !dir.mkdirs()) {
                return "";
            }
            outFile = new File(dir, "video-" + System.currentTimeMillis() + ".mp4");
            Uri outUri = PyMobileFileProvider.uriForFile(activity, outFile);
            intent.putExtra(MediaStore.EXTRA_OUTPUT, outUri);
            intent.setClipData(ClipData.newRawUri("output", outUri));
            intent.addFlags(
                Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION
            );
        } catch (Throwable err) {
            Log.w(TAG, "recordVideo: failed to prepare output URI", err);
            return "";
        }

        final int code = REQUEST_BASE + (nextRequest.getAndIncrement() % 200);
        final PendingCapture capture = new PendingCapture(true, outFile, 100, "");
        pending.put(code, capture);

        final Intent launch = intent;
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    activity.startActivityForResult(launch, code);
                } catch (Throwable err) {
                    Log.w(TAG, "recordVideo launch failed", err);
                    capture.latch.countDown();
                }
            }
        });

        try {
            capture.latch.await(180, TimeUnit.SECONDS);
        } catch (InterruptedException err) {
            Thread.currentThread().interrupt();
        } finally {
            pending.remove(code);
        }
        return capture.resultJson;
    }

    /** Forwarded from {@code MainActivity.onActivityResult}. */
    public static void onActivityResult(int requestCode, int resultCode, Intent data) {
        PendingCapture capture = pending.get(requestCode);
        if (capture == null) {
            return;
        }
        try {
            if (resultCode != Activity.RESULT_OK) {
                deleteQuietly(capture.outputFile);
                return;
            }
            Activity activity = ServiceBridge.currentActivity();
            if (capture.isVideo) {
                capture.resultJson = finalizeVideo(activity, capture, data);
            } else {
                capture.resultJson = finalizePhoto(activity, capture, data);
            }
        } catch (Throwable err) {
            Log.w(TAG, "CameraService.onActivityResult failed", err);
            deleteQuietly(capture.outputFile);
        } finally {
            capture.latch.countDown();
        }
    }

    /** Release any blocked camera caller when the Activity is destroyed. */
    public static void cancelPending() {
        for (Integer code : new ArrayList<>(pending.keySet())) {
            PendingCapture capture = pending.remove(code);
            if (capture != null) {
                deleteQuietly(capture.outputFile);
                capture.latch.countDown();
            }
        }
    }

    private static String finalizePhoto(Activity activity, PendingCapture capture, Intent data)
        throws Exception {
        File file = capture.outputFile;
        if (!file.isFile() || file.length() == 0) {
            if (data != null && data.getData() != null && activity != null) {
                copyUriToFile(activity, data.getData(), file);
            } else if (data != null && data.getExtras() != null) {
                Bundle extras = data.getExtras();
                Object raw = extras.get("data");
                if (raw instanceof Bitmap) {
                    try (FileOutputStream out = new FileOutputStream(file)) {
                        ((Bitmap) raw).compress(Bitmap.CompressFormat.JPEG, capture.quality, out);
                    }
                }
            }
        } else if (capture.quality < 100) {
            Bitmap bmp = BitmapFactory.decodeFile(file.getAbsolutePath());
            if (bmp != null) {
                try (FileOutputStream out = new FileOutputStream(file)) {
                    bmp.compress(Bitmap.CompressFormat.JPEG, capture.quality, out);
                } finally {
                    bmp.recycle();
                }
            }
        }
        if (!file.isFile() || file.length() == 0) {
            deleteQuietly(file);
            return "";
        }
        File finalFile = file;
        if (!capture.saveTo.isEmpty()) {
            File dest = new File(capture.saveTo);
            PyMobileFileProvider.copyFile(file, dest);
            finalFile = dest;
        }
        BitmapFactory.Options opts = new BitmapFactory.Options();
        opts.inJustDecodeBounds = true;
        BitmapFactory.decodeFile(finalFile.getAbsolutePath(), opts);

        JSONObject obj = new JSONObject();
        obj.put("path", finalFile.getAbsolutePath());
        obj.put("width", Math.max(0, opts.outWidth));
        obj.put("height", Math.max(0, opts.outHeight));
        obj.put("mime", "image/jpeg");
        return obj.toString();
    }

    private static String finalizeVideo(Activity activity, PendingCapture capture, Intent data)
        throws Exception {
        File file = capture.outputFile;
        if ((!file.isFile() || file.length() == 0)
            && data != null
            && data.getData() != null
            && activity != null) {
            copyUriToFile(activity, data.getData(), file);
        }
        if (!file.isFile() || file.length() == 0) {
            deleteQuietly(file);
            return "";
        }
        long durationMs = 0L;
        MediaMetadataRetriever retriever = new MediaMetadataRetriever();
        try {
            retriever.setDataSource(file.getAbsolutePath());
            String raw = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION);
            if (raw != null && !raw.isEmpty()) {
                durationMs = Long.parseLong(raw);
            }
        } catch (Throwable ignored) {
        } finally {
            try {
                retriever.release();
            } catch (Throwable ignored) {
            }
        }
        JSONObject obj = new JSONObject();
        obj.put("path", file.getAbsolutePath());
        obj.put("duration_ms", Math.max(0L, durationMs));
        obj.put("mime", "video/mp4");
        return obj.toString();
    }

    private static void copyUriToFile(Activity activity, Uri uri, File dest) throws Exception {
        try (InputStream in = activity.getContentResolver().openInputStream(uri);
             OutputStream out = new FileOutputStream(dest)) {
            if (in == null) {
                return;
            }
            byte[] buf = new byte[16384];
            int n;
            while ((n = in.read(buf)) >= 0) {
                if (n > 0) {
                    out.write(buf, 0, n);
                }
            }
            out.flush();
        }
    }

    private static void deleteQuietly(File file) {
        if (file != null && file.exists()) {
            file.delete();
        }
    }
}
