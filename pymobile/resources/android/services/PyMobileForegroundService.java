package org.pymobile.app.services;

import android.app.Activity;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;

/**
 * Android Foreground Service keeping long-running Python tasks alive.
 */
public final class PyMobileForegroundService extends Service {
    private static final String EXTRA_TITLE = "title";
    private static final String EXTRA_BODY = "body";
    private static final String EXTRA_TYPE = "service_type";
    private static final String EXTRA_ID = "notification_id";
    private static final String EXTRA_CHANNEL_ID = "channel_id";
    private static final String EXTRA_CHANNEL_NAME = "channel_name";

    private static volatile boolean running = false;
    private static volatile int activeNotificationId = 9001;
    private static volatile String activeChannelId = "pymobile.foreground";
    /** Application context so update()/stop() still succeed when Activity is gone. */
    private static volatile Context appContext;

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public void onCreate() {
        super.onCreate();
        appContext = getApplicationContext();
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        appContext = getApplicationContext();
        if (intent == null) {
            return START_NOT_STICKY;
        }
        String title = intent.getStringExtra(EXTRA_TITLE);
        String body = intent.getStringExtra(EXTRA_BODY);
        String serviceType = intent.getStringExtra(EXTRA_TYPE);
        int notificationId = intent.getIntExtra(EXTRA_ID, 9001);
        String channelId = intent.getStringExtra(EXTRA_CHANNEL_ID);
        String channelName = intent.getStringExtra(EXTRA_CHANNEL_NAME);
        if (channelId == null || channelId.isEmpty()) {
            channelId = "pymobile.foreground";
        }
        if (channelName == null || channelName.isEmpty()) {
            channelName = "Background Service";
        }
        activeNotificationId = notificationId;
        activeChannelId = channelId;

        ensureChannel(this, channelId, channelName);
        Notification notification = buildNotification(this, channelId, title, body);
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(notificationId, notification, mapServiceType(serviceType));
        } else {
            startForeground(notificationId, notification);
        }
        running = true;
        return START_STICKY;
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onDestroy() {
        running = false;
        if (Build.VERSION.SDK_INT >= 24) {
            stopForeground(Service.STOP_FOREGROUND_REMOVE);
        } else {
            stopForeground(true);
        }
        super.onDestroy();
    }

    private static Context resolveContext() {
        Activity activity = ServiceBridge.currentActivity();
        if (activity != null) {
            appContext = activity.getApplicationContext();
            return appContext;
        }
        return appContext;
    }

    public static boolean start(
        String title,
        String body,
        String serviceType,
        int notificationId,
        String channelId,
        String channelName,
        String icon
    ) {
        Context ctx = resolveContext();
        if (ctx == null) {
            return false;
        }
        Intent intent = new Intent(ctx, PyMobileForegroundService.class);
        intent.putExtra(EXTRA_TITLE, title);
        intent.putExtra(EXTRA_BODY, body);
        intent.putExtra(EXTRA_TYPE, serviceType);
        intent.putExtra(EXTRA_ID, notificationId);
        intent.putExtra(EXTRA_CHANNEL_ID, channelId);
        intent.putExtra(EXTRA_CHANNEL_NAME, channelName);
        if (Build.VERSION.SDK_INT >= 26) {
            ctx.startForegroundService(intent);
        } else {
            ctx.startService(intent);
        }
        return true;
    }

    public static boolean update(String title, String body) {
        if (!running) {
            return false;
        }
        Context ctx = resolveContext();
        if (ctx == null) {
            return false;
        }
        NotificationManager nm = (NotificationManager) ctx.getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null) {
            return false;
        }
        nm.notify(activeNotificationId, buildNotification(ctx, activeChannelId, title, body));
        return true;
    }

    public static boolean stop() {
        Context ctx = resolveContext();
        if (ctx == null) {
            return false;
        }
        running = false;
        return ctx.stopService(new Intent(ctx, PyMobileForegroundService.class));
    }

    private static void ensureChannel(Context ctx, String channelId, String channelName) {
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationManager nm = (NotificationManager) ctx.getSystemService(Context.NOTIFICATION_SERVICE);
            if (nm != null && nm.getNotificationChannel(channelId) == null) {
                nm.createNotificationChannel(
                    new NotificationChannel(channelId, channelName, NotificationManager.IMPORTANCE_LOW)
                );
            }
        }
    }

    private static Notification buildNotification(Context ctx, String channelId, String title, String body) {
        Notification.Builder builder = Build.VERSION.SDK_INT >= 26
            ? new Notification.Builder(ctx, channelId)
            : new Notification.Builder(ctx);
        builder.setContentTitle(title == null ? "" : title)
            .setContentText(body == null ? "" : body)
            .setSmallIcon(ctx.getApplicationInfo().icon)
            .setOngoing(true);
        Intent launch = ctx.getPackageManager().getLaunchIntentForPackage(ctx.getPackageName());
        if (launch != null) {
            launch.addFlags(
                Intent.FLAG_ACTIVITY_SINGLE_TOP
                    | Intent.FLAG_ACTIVITY_CLEAR_TOP
                    | Intent.FLAG_ACTIVITY_NEW_TASK
            );
            android.app.PendingIntent pi = android.app.PendingIntent.getActivity(
                ctx,
                activeNotificationId,
                launch,
                android.app.PendingIntent.FLAG_UPDATE_CURRENT
                    | android.app.PendingIntent.FLAG_IMMUTABLE
            );
            builder.setContentIntent(pi);
        }
        return builder.build();
    }

    private static int mapServiceType(String type) {
        if (Build.VERSION.SDK_INT < 29 || type == null) {
            return 0;
        }
        switch (type) {
            case "location":
                return ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION;
            case "mediaPlayback":
                return ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK;
            case "camera":
                return Build.VERSION.SDK_INT >= 30 ? ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA : 0;
            case "microphone":
                return Build.VERSION.SDK_INT >= 30 ? ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE : 0;
            case "connectedDevice":
                return ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE;
            case "dataSync":
            default:
                return ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC;
        }
    }
}
