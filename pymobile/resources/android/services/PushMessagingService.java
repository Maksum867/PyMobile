package org.pymobile.app.services;

import java.lang.reflect.Method;

/**
 * Android-side FCM token and incoming message bridge.
 *
 * Uses reflection to interact with FirebaseMessaging when Firebase AARs are
 * included via a native plugin so the core launcher compiles against plain
 * android.jar without requiring Firebase SDK at compile time.
 */
public final class PushMessagingService {
    private static volatile String cachedToken = "";

    private PushMessagingService() {}

    public static void onTokenRefreshed(String token) {
        cachedToken = token == null ? "" : token;
        ServiceBridge.dispatchEvent("", "fcm_token", cachedToken);
    }

    public static void onMessageReceived(String jsonPayload) {
        ServiceBridge.dispatchEvent("", "fcm_message", jsonPayload == null ? "{}" : jsonPayload);
    }

    public static String getToken() {
        if (!cachedToken.isEmpty()) {
            return cachedToken;
        }
        try {
            Class<?> fcmClass = Class.forName("com.google.firebase.messaging.FirebaseMessaging");
            Method getInstance = fcmClass.getMethod("getInstance");
            Object instance = getInstance.invoke(null);
            Method getToken = fcmClass.getMethod("getToken");
            Object task = getToken.invoke(instance);
            if (task != null) {
                Class<?> tasksClass = Class.forName("com.google.android.gms.tasks.Tasks");
                Method await = tasksClass.getMethod("await", Class.forName("com.google.android.gms.tasks.Task"));
                Object result = await.invoke(null, task);
                if (result != null) {
                    cachedToken = String.valueOf(result);
                    return cachedToken;
                }
            }
        } catch (Throwable ignored) {
            // Firebase Messaging SDK not bundled.
        }
        return cachedToken;
    }

    public static boolean deleteToken() {
        cachedToken = "";
        try {
            Class<?> fcmClass = Class.forName("com.google.firebase.messaging.FirebaseMessaging");
            Object instance = fcmClass.getMethod("getInstance").invoke(null);
            fcmClass.getMethod("deleteToken").invoke(instance);
            return true;
        } catch (Throwable ignored) {
            return false;
        }
    }

    public static boolean subscribe(String topic) {
        return topicAction("subscribeToTopic", topic);
    }

    public static boolean unsubscribe(String topic) {
        return topicAction("unsubscribeFromTopic", topic);
    }

    private static boolean topicAction(String methodName, String topic) {
        if (topic == null || topic.isEmpty()) {
            return false;
        }
        try {
            Class<?> fcmClass = Class.forName("com.google.firebase.messaging.FirebaseMessaging");
            Object instance = fcmClass.getMethod("getInstance").invoke(null);
            fcmClass.getMethod(methodName, String.class).invoke(instance, topic);
            return true;
        } catch (Throwable ignored) {
            return false;
        }
    }
}
