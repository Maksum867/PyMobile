package org.pymobile.app.services;

import android.os.Handler;
import android.os.Looper;
import java.lang.reflect.Method;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import org.json.JSONObject;

/**
 * Installs a JVM UncaughtExceptionHandler and a Looper main-thread watchdog
 * that forward native crashes and ANRs to PyMobile's telemetry pipeline.
 */
public final class CrashAnrMonitor {
    private static final AtomicBoolean installed = new AtomicBoolean(false);
    private static volatile boolean running = false;

    private CrashAnrMonitor() {}

    public static void install(final long anrThresholdMs) {
        if (!installed.compareAndSet(false, true)) {
            return;
        }
        final Thread.UncaughtExceptionHandler previous = Thread.getDefaultUncaughtExceptionHandler();
        Thread.setDefaultUncaughtExceptionHandler(
                new Thread.UncaughtExceptionHandler() {
                    @Override
                    public void uncaughtException(Thread thread, Throwable ex) {
                        try {
                            JSONObject obj = new JSONObject();
                            obj.put("thread", thread.getName());
                            obj.put("type", ex.getClass().getName());
                            obj.put("message", ex.getMessage() != null ? ex.getMessage() : "");
                            dispatch("native_crash", obj.toString());
                        } catch (Throwable ignored) {
                        }
                        if (previous != null) {
                            previous.uncaughtException(thread, ex);
                        }
                    }
                });

        running = true;
        final long threshold = Math.max(1000L, anrThresholdMs);
        final Handler mainHandler = new Handler(Looper.getMainLooper());
        Thread watchdog = new Thread(new Runnable() {
            @Override
            public void run() {
                while (running) {
                    final CountDownLatch latch = new CountDownLatch(1);
                    long start = System.currentTimeMillis();
                    mainHandler.post(new Runnable() {
                        @Override
                        public void run() {
                            latch.countDown();
                        }
                    });
                    try {
                        if (!latch.await(threshold, TimeUnit.MILLISECONDS) && running) {
                            long elapsed = System.currentTimeMillis() - start;
                            JSONObject obj = new JSONObject();
                            obj.put("duration_ms", elapsed);
                            obj.put("source", "android-looper");
                            dispatch("anr", obj.toString());
                        }
                        Thread.sleep(Math.max(500L, threshold / 2));
                    } catch (InterruptedException ignored) {
                        break;
                    } catch (Throwable ignored) {
                    }
                }
            }
        }, "PyMobile-Java-ANR");
        watchdog.setDaemon(true);
        watchdog.start();
    }

    public static void stop() {
        running = false;
    }

    private static void dispatch(String kind, String value) {
        try {
            Class<?> nativeCls = Class.forName("org.pymobile.app.Native");
            Method method = nativeCls.getMethod("dispatchEvent", String.class, String.class, String.class);
            method.invoke(null, "__telemetry__", kind, value);
        } catch (Throwable ignored) {
        }
    }
}
