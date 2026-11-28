package org.pymobile.app.services;

import android.app.Activity;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import org.pymobile.app.MainActivity;
import org.pymobile.app.Native;

/**
 * Reflection bridge to MainActivity and Native without altering prebuilt dex sources.
 */
final class ServiceBridge {
    private ServiceBridge() {}

    static Activity currentActivity() {
        try {
            Field field = MainActivity.class.getDeclaredField("instance");
            field.setAccessible(true);
            Object value = field.get(null);
            if (value instanceof Activity) {
                return (Activity) value;
            }
        } catch (Throwable ignored) {
        }
        return null;
    }

    static void dispatchEvent(String widgetId, String kind, String value) {
        try {
            Method method = Native.class.getDeclaredMethod(
                "dispatchEvent", String.class, String.class, String.class
            );
            method.setAccessible(true);
            method.invoke(null, widgetId, kind, value);
        } catch (Throwable ignored) {
        }
    }
}
