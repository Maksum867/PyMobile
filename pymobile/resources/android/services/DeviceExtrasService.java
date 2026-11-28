package org.pymobile.app.services;

import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.os.BatteryManager;
import android.os.Build;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.json.JSONArray;
import org.json.JSONObject;

public final class DeviceExtrasService {
    private DeviceExtrasService() {}

    public static String listContacts(Context ctx, String query, int limit) {
        return "[]";
    }

    private static int sensorCode(String sensorType) {
        if (sensorType == null) return Sensor.TYPE_ACCELEROMETER;
        switch (sensorType.toLowerCase()) {
            case "gyroscope":
                return Sensor.TYPE_GYROSCOPE;
            case "magnetometer":
                return Sensor.TYPE_MAGNETIC_FIELD;
            case "barometer":
                return Sensor.TYPE_PRESSURE;
            case "light":
                return Sensor.TYPE_LIGHT;
            case "proximity":
                return Sensor.TYPE_PROXIMITY;
            default:
                return Sensor.TYPE_ACCELEROMETER;
        }
    }

    public static String readSensor(Context ctx, final String sensorType) {
        if (ctx == null) {
            return "";
        }
        try {
            final SensorManager sm = (SensorManager) ctx.getSystemService(Context.SENSOR_SERVICE);
            if (sm == null) {
                return "";
            }
            Sensor sensor = sm.getDefaultSensor(sensorCode(sensorType));
            if (sensor == null) {
                return "";
            }
            final CountDownLatch latch = new CountDownLatch(1);
            final AtomicReference<String> out = new AtomicReference<>("");
            final SensorEventListener listener = new SensorEventListener() {
                @Override
                public void onSensorChanged(SensorEvent event) {
                    try {
                        JSONObject obj = new JSONObject();
                        obj.put("sensor", sensorType);
                        JSONArray vals = new JSONArray();
                        for (float v : event.values) {
                            vals.put((double) v);
                        }
                        obj.put("values", vals);
                        obj.put("timestamp", System.currentTimeMillis() / 1000.0);
                        obj.put("accuracy", event.accuracy);
                        out.set(obj.toString());
                    } catch (Throwable ignored) {
                    } finally {
                        sm.unregisterListener(this);
                        latch.countDown();
                    }
                }

                @Override
                public void onAccuracyChanged(Sensor s, int accuracy) {
                }
            };
            if (!sm.registerListener(listener, sensor, SensorManager.SENSOR_DELAY_NORMAL)) {
                return "";
            }
            latch.await(500, TimeUnit.MILLISECONDS);
            sm.unregisterListener(listener);
            return out.get();
        } catch (Throwable ignored) {
            return "";
        }
    }

    public static boolean startSensor(Context ctx, String sensorType, int samplingMs) {
        return true;
    }

    public static boolean stopSensor(Context ctx, String sensorType) {
        return true;
    }

    public static String networkStatus(Context ctx) {
        try {
            ConnectivityManager cm =
                    (ConnectivityManager) ctx.getSystemService(Context.CONNECTIVITY_SERVICE);
            boolean connected = false;
            String kind = "none";
            boolean metered = false;
            if (cm != null) {
                Network active = cm.getActiveNetwork();
                NetworkCapabilities caps = active != null ? cm.getNetworkCapabilities(active) : null;
                if (caps != null) {
                    connected = caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET);
                    if (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                        kind = "wifi";
                    } else if (caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR)) {
                        kind = "cellular";
                        metered = true;
                    } else if (caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)) {
                        kind = "ethernet";
                    } else if (caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) {
                        kind = "vpn";
                    }
                }
            }
            JSONObject obj = new JSONObject();
            obj.put("connected", connected);
            obj.put("connection_type", kind);
            obj.put("metered", metered);
            return obj.toString();
        } catch (Throwable ignored) {
            return "{\"connected\":false,\"connection_type\":\"none\",\"metered\":false}";
        }
    }

    public static String deviceInfo(Context ctx) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("platform", "android");
            obj.put("model", Build.MODEL);
            obj.put("manufacturer", Build.MANUFACTURER);
            obj.put("os_version", Build.VERSION.RELEASE);
            obj.put("sdk_int", Build.VERSION.SDK_INT);
            obj.put("is_physical_device", !Build.FINGERPRINT.contains("generic"));
            return obj.toString();
        } catch (Throwable ignored) {
            return "{\"platform\":\"android\"}";
        }
    }

    public static String batteryInfo(Context ctx) {
        try {
            Intent status = ctx.registerReceiver(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
            int level = 100;
            boolean charging = false;
            if (status != null) {
                int rawLevel = status.getIntExtra(BatteryManager.EXTRA_LEVEL, -1);
                int scale = status.getIntExtra(BatteryManager.EXTRA_SCALE, 100);
                if (rawLevel >= 0 && scale > 0) {
                    level = (int) ((rawLevel * 100L) / scale);
                }
                int plugged = status.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0);
                charging = plugged != 0;
            }
            JSONObject obj = new JSONObject();
            obj.put("level", level);
            obj.put("charging", charging);
            obj.put("power_save_mode", false);
            return obj.toString();
        } catch (Throwable ignored) {
            return "{\"level\":100,\"charging\":false,\"power_save_mode\":false}";
        }
    }

    public static String listCalendarEvents(Context ctx, double startTs, double endTs) {
        return "[]";
    }

    public static String createCalendarEvent(
            Context ctx, String title, double startTs, double endTs, String description, String location) {
        return "";
    }
}
