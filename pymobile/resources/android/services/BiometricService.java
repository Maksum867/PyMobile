package org.pymobile.app.services;

import android.app.Activity;
import android.app.KeyguardManager;
import android.content.Context;
import android.content.DialogInterface;
import android.hardware.biometrics.BiometricManager;
import android.hardware.biometrics.BiometricPrompt;
import android.os.Build;
import android.os.CancellationSignal;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.json.JSONObject;

/**
 * Android BiometricPrompt / BiometricManager helper (API 28+).
 */
public final class BiometricService {
    private BiometricService() {}

    public static String status() {
        Activity activity = ServiceBridge.currentActivity();
        if (activity == null) {
            return "unavailable";
        }
        if (Build.VERSION.SDK_INT >= 29) {
            BiometricManager bm = activity.getSystemService(BiometricManager.class);
            if (bm == null) {
                return "unavailable";
            }
            int res = bm.canAuthenticate();
            if (res == BiometricManager.BIOMETRIC_SUCCESS) {
                return "available";
            }
            if (res == BiometricManager.BIOMETRIC_ERROR_NONE_ENROLLED) {
                return "not_enrolled";
            }
            if (res == BiometricManager.BIOMETRIC_ERROR_NO_HARDWARE
                || res == BiometricManager.BIOMETRIC_ERROR_HW_UNAVAILABLE) {
                return "no_hardware";
            }
            return "unavailable";
        }
        KeyguardManager km = (KeyguardManager) activity.getSystemService(Context.KEYGUARD_SERVICE);
        if (km != null && km.isDeviceSecure()) {
            return "available";
        }
        return "unavailable";
    }

    public static String authenticate(
        String title,
        String subtitle,
        String reason,
        String negativeButton,
        boolean allowDeviceCredential
    ) {
        Activity activity = ServiceBridge.currentActivity();
        if (activity == null || Build.VERSION.SDK_INT < 28) {
            return jsonResult(false, "unavailable", "BiometricPrompt requires Android 9+", "");
        }
        final CountDownLatch latch = new CountDownLatch(1);
        final AtomicReference<String> outcome = new AtomicReference<>(
            jsonResult(false, "timeout", "Authentication timed out", "")
        );

        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    BiometricPrompt.Builder builder = new BiometricPrompt.Builder(activity)
                        .setTitle(title == null || title.isEmpty() ? "Authenticate" : title)
                        .setDescription(reason == null ? "" : reason);
                    if (subtitle != null && !subtitle.isEmpty()) {
                        builder.setSubtitle(subtitle);
                    }
                    if (allowDeviceCredential && Build.VERSION.SDK_INT >= 29) {
                        builder.setDeviceCredentialAllowed(true);
                    } else {
                        builder.setNegativeButton(
                            negativeButton == null || negativeButton.isEmpty() ? "Cancel" : negativeButton,
                            activity.getMainExecutor(),
                            new DialogInterface.OnClickListener() {
                                @Override
                                public void onClick(DialogInterface dialog, int which) {
                                    outcome.set(jsonResult(false, "user_canceled", "Canceled", ""));
                                    latch.countDown();
                                }
                            }
                        );
                    }
                    BiometricPrompt prompt = builder.build();
                    prompt.authenticate(
                        new CancellationSignal(),
                        activity.getMainExecutor(),
                        new BiometricPrompt.AuthenticationCallback() {
                            @Override
                            public void onAuthenticationSucceeded(BiometricPrompt.AuthenticationResult result) {
                                outcome.set(jsonResult(true, "", "", "biometric"));
                                latch.countDown();
                            }

                            @Override
                            public void onAuthenticationError(int errorCode, CharSequence errString) {
                                outcome.set(jsonResult(false, String.valueOf(errorCode), String.valueOf(errString), ""));
                                latch.countDown();
                            }
                        }
                    );
                } catch (Throwable err) {
                    outcome.set(jsonResult(false, "error", String.valueOf(err.getMessage()), ""));
                    latch.countDown();
                }
            }
        });

        try {
            latch.await(120, TimeUnit.SECONDS);
        } catch (InterruptedException ignored) {
            Thread.currentThread().interrupt();
        }
        return outcome.get();
    }

    private static String jsonResult(boolean ok, String code, String message, String method) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("authenticated", ok);
            obj.put("error_code", code);
            obj.put("error_message", message);
            obj.put("method", method);
            return obj.toString();
        } catch (Throwable ignored) {
            return "{\"authenticated\":false}";
        }
    }
}
