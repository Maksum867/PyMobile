package org.pymobile.app.services;

import android.content.ContentResolver;
import android.content.ContentUris;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.database.Cursor;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.BatteryManager;
import android.os.Build;
import android.os.PowerManager;
import android.provider.CalendarContract;
import android.provider.ContactsContract;
import android.util.Log;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TimeZone;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Android platform integrations for contacts, continuous and one-shot hardware
 * sensors, live network connectivity monitoring, device/battery telemetry, and
 * system calendar read/write.
 */
public final class DeviceExtrasService {
    private static final String TAG = "pymobile";
    private static final ConcurrentHashMap<String, SensorEventListener> activeSensors =
        new ConcurrentHashMap<>();
    private static volatile Context appContext;
    private static ConnectivityManager.NetworkCallback networkCallback;

    private DeviceExtrasService() {}

    private static Context resolveContext(Context ctx) {
        if (ctx != null) {
            appContext = ctx.getApplicationContext();
            return appContext;
        }
        if (appContext != null) {
            return appContext;
        }
        Context act = ServiceBridge.currentActivity();
        if (act != null) {
            appContext = act.getApplicationContext();
        }
        return appContext;
    }

    // -- Contacts ----------------------------------------------------------

    public static String listContacts(Context ctx, String query, int limit) {
        Context resolved = resolveContext(ctx);
        if (resolved == null || limit <= 0) {
            return "[]";
        }
        String needle = query == null ? "" : query.trim().toLowerCase(Locale.ROOT);
        ContentResolver resolver = resolved.getContentResolver();
        Map<String, String> names = new LinkedHashMap<>();
        Map<String, List<String>> phones = new LinkedHashMap<>();
        Map<String, List<String>> emails = new LinkedHashMap<>();

        try {
            try (Cursor c = resolver.query(
                ContactsContract.Contacts.CONTENT_URI,
                new String[]{
                    ContactsContract.Contacts._ID,
                    ContactsContract.Contacts.DISPLAY_NAME_PRIMARY,
                },
                null,
                null,
                ContactsContract.Contacts.DISPLAY_NAME_PRIMARY + " ASC"
            )) {
                if (c != null) {
                    int idIdx = c.getColumnIndex(ContactsContract.Contacts._ID);
                    int nameIdx = c.getColumnIndex(ContactsContract.Contacts.DISPLAY_NAME_PRIMARY);
                    while (c.moveToNext()) {
                        String id = idIdx >= 0 ? c.getString(idIdx) : null;
                        if (id == null || id.isEmpty()) {
                            continue;
                        }
                        String name = nameIdx >= 0 && c.getString(nameIdx) != null
                            ? c.getString(nameIdx)
                            : "";
                        names.put(id, name);
                    }
                }
            }
            if (names.isEmpty()) {
                return "[]";
            }

            try (Cursor pc = resolver.query(
                ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
                new String[]{
                    ContactsContract.CommonDataKinds.Phone.CONTACT_ID,
                    ContactsContract.CommonDataKinds.Phone.NUMBER,
                },
                null,
                null,
                null
            )) {
                if (pc != null) {
                    int idIdx = pc.getColumnIndex(ContactsContract.CommonDataKinds.Phone.CONTACT_ID);
                    int numIdx = pc.getColumnIndex(ContactsContract.CommonDataKinds.Phone.NUMBER);
                    while (pc.moveToNext()) {
                        String id = idIdx >= 0 ? pc.getString(idIdx) : null;
                        String num = numIdx >= 0 ? pc.getString(numIdx) : null;
                        if (id != null && num != null && !num.trim().isEmpty() && names.containsKey(id)) {
                            List<String> list = phones.get(id);
                            if (list == null) {
                                list = new ArrayList<>();
                                phones.put(id, list);
                            }
                            String trimmed = num.trim();
                            if (!list.contains(trimmed)) {
                                list.add(trimmed);
                            }
                        }
                    }
                }
            }

            try (Cursor ec = resolver.query(
                ContactsContract.CommonDataKinds.Email.CONTENT_URI,
                new String[]{
                    ContactsContract.CommonDataKinds.Email.CONTACT_ID,
                    ContactsContract.CommonDataKinds.Email.ADDRESS,
                },
                null,
                null,
                null
            )) {
                if (ec != null) {
                    int idIdx = ec.getColumnIndex(ContactsContract.CommonDataKinds.Email.CONTACT_ID);
                    int addrIdx = ec.getColumnIndex(ContactsContract.CommonDataKinds.Email.ADDRESS);
                    while (ec.moveToNext()) {
                        String id = idIdx >= 0 ? ec.getString(idIdx) : null;
                        String addr = addrIdx >= 0 ? ec.getString(addrIdx) : null;
                        if (id != null && addr != null && !addr.trim().isEmpty() && names.containsKey(id)) {
                            List<String> list = emails.get(id);
                            if (list == null) {
                                list = new ArrayList<>();
                                emails.put(id, list);
                            }
                            String trimmed = addr.trim();
                            if (!list.contains(trimmed)) {
                                list.add(trimmed);
                            }
                        }
                    }
                }
            }

            JSONArray out = new JSONArray();
            for (Map.Entry<String, String> entry : names.entrySet()) {
                if (out.length() >= limit) {
                    break;
                }
                String id = entry.getKey();
                String name = entry.getValue();
                List<String> ph = phones.get(id);
                List<String> em = emails.get(id);
                if (!needle.isEmpty() && !contactMatches(needle, name, ph, em)) {
                    continue;
                }
                JSONObject obj = new JSONObject();
                obj.put("contact_id", id);
                obj.put("display_name", name);
                JSONArray phArr = new JSONArray();
                if (ph != null) {
                    for (String p : ph) {
                        phArr.put(p);
                    }
                }
                JSONArray emArr = new JSONArray();
                if (em != null) {
                    for (String e : em) {
                        emArr.put(e);
                    }
                }
                obj.put("phones", phArr);
                obj.put("emails", emArr);
                out.put(obj);
            }
            return out.toString();
        } catch (SecurityException err) {
            Log.w(TAG, "listContacts denied by READ_CONTACTS permission", err);
            return "[]";
        } catch (Throwable err) {
            Log.w(TAG, "listContacts failed", err);
            return "[]";
        }
    }

    private static boolean contactMatches(
        String needle, String name, List<String> phones, List<String> emails
    ) {
        if (name != null && name.toLowerCase(Locale.ROOT).contains(needle)) {
            return true;
        }
        if (phones != null) {
            for (String p : phones) {
                if (p.toLowerCase(Locale.ROOT).contains(needle)) {
                    return true;
                }
            }
        }
        if (emails != null) {
            for (String e : emails) {
                if (e.toLowerCase(Locale.ROOT).contains(needle)) {
                    return true;
                }
            }
        }
        return false;
    }

    // -- Hardware sensors --------------------------------------------------

    private static String normalizeSensor(String sensorType) {
        return sensorType == null ? "accelerometer" : sensorType.trim().toLowerCase(Locale.ROOT);
    }

    private static int sensorCode(String sensorType) {
        switch (normalizeSensor(sensorType)) {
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

    private static String sensorEventJson(String sensorType, SensorEvent event) throws Exception {
        JSONObject obj = new JSONObject();
        obj.put("sensor", normalizeSensor(sensorType));
        JSONArray vals = new JSONArray();
        for (float v : event.values) {
            vals.put((double) v);
        }
        obj.put("values", vals);
        obj.put("timestamp", System.currentTimeMillis() / 1000.0);
        obj.put("accuracy", event.accuracy);
        return obj.toString();
    }

    public static String readSensor(Context ctx, final String sensorType) {
        Context resolved = resolveContext(ctx);
        if (resolved == null) {
            return "";
        }
        try {
            final SensorManager sm =
                (SensorManager) resolved.getSystemService(Context.SENSOR_SERVICE);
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
                        out.set(sensorEventJson(sensorType, event));
                    } catch (Throwable ignored) {
                    } finally {
                        sm.unregisterListener(this);
                        latch.countDown();
                    }
                }

                @Override
                public void onAccuracyChanged(Sensor s, int accuracy) {}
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

    public static synchronized boolean startSensor(Context ctx, String sensorType, int samplingMs) {
        Context resolved = resolveContext(ctx);
        if (resolved == null) {
            return false;
        }
        final String key = normalizeSensor(sensorType);
        SensorManager sm = (SensorManager) resolved.getSystemService(Context.SENSOR_SERVICE);
        if (sm == null) {
            return false;
        }
        Sensor sensor = sm.getDefaultSensor(sensorCode(key));
        if (sensor == null) {
            return false;
        }
        stopSensor(resolved, key);

        SensorEventListener listener = new SensorEventListener() {
            @Override
            public void onSensorChanged(SensorEvent event) {
                try {
                    ServiceBridge.dispatchEvent("", "sensor", sensorEventJson(key, event));
                } catch (Throwable ignored) {
                }
            }

            @Override
            public void onAccuracyChanged(Sensor s, int accuracy) {}
        };
        int samplingUs = Math.max(10_000, Math.max(1, samplingMs) * 1000);
        boolean ok = sm.registerListener(listener, sensor, samplingUs);
        if (ok) {
            activeSensors.put(key, listener);
        }
        return ok;
    }

    public static synchronized boolean stopSensor(Context ctx, String sensorType) {
        String key = normalizeSensor(sensorType);
        SensorEventListener listener = activeSensors.remove(key);
        if (listener == null) {
            return false;
        }
        Context resolved = resolveContext(ctx);
        if (resolved != null) {
            SensorManager sm = (SensorManager) resolved.getSystemService(Context.SENSOR_SERVICE);
            if (sm != null) {
                sm.unregisterListener(listener);
            }
        }
        return true;
    }

    // -- Connectivity ------------------------------------------------------

    public static String networkStatus(Context ctx) {
        Context resolved = resolveContext(ctx);
        try {
            ConnectivityManager cm = resolved == null
                ? null
                : (ConnectivityManager) resolved.getSystemService(Context.CONNECTIVITY_SERVICE);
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
                    } else if (caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)) {
                        kind = "ethernet";
                    } else if (caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) {
                        kind = "vpn";
                    }
                    metered = cm.isActiveNetworkMetered();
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

    public static synchronized boolean startNetworkMonitor(Context ctx) {
        final Context resolved = resolveContext(ctx);
        if (resolved == null) {
            return false;
        }
        if (networkCallback != null) {
            return true;
        }
        ConnectivityManager cm =
            (ConnectivityManager) resolved.getSystemService(Context.CONNECTIVITY_SERVICE);
        if (cm == null) {
            return false;
        }
        ConnectivityManager.NetworkCallback cb = new ConnectivityManager.NetworkCallback() {
            private void push() {
                ServiceBridge.dispatchEvent("", "connectivity", networkStatus(resolved));
            }

            @Override
            public void onAvailable(Network network) {
                push();
            }

            @Override
            public void onLost(Network network) {
                push();
            }

            @Override
            public void onCapabilitiesChanged(Network network, NetworkCapabilities caps) {
                push();
            }
        };
        try {
            cm.registerDefaultNetworkCallback(cb);
            networkCallback = cb;
            return true;
        } catch (SecurityException err) {
            Log.w(TAG, "startNetworkMonitor denied by ACCESS_NETWORK_STATE", err);
            return false;
        } catch (Throwable err) {
            Log.w(TAG, "startNetworkMonitor failed", err);
            return false;
        }
    }

    public static synchronized boolean stopNetworkMonitor(Context ctx) {
        ConnectivityManager.NetworkCallback cb = networkCallback;
        networkCallback = null;
        if (cb == null) {
            return false;
        }
        Context resolved = resolveContext(ctx);
        if (resolved != null) {
            ConnectivityManager cm =
                (ConnectivityManager) resolved.getSystemService(Context.CONNECTIVITY_SERVICE);
            if (cm != null) {
                try {
                    cm.unregisterNetworkCallback(cb);
                } catch (Throwable ignored) {
                }
            }
        }
        return true;
    }

    // -- Device & Battery info --------------------------------------------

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
        Context resolved = resolveContext(ctx);
        try {
            Intent status = resolved == null
                ? null
                : resolved.registerReceiver(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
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
            boolean powerSave = false;
            if (resolved != null) {
                PowerManager pm = (PowerManager) resolved.getSystemService(Context.POWER_SERVICE);
                if (pm != null) {
                    powerSave = pm.isPowerSaveMode();
                }
            }
            JSONObject obj = new JSONObject();
            obj.put("level", level);
            obj.put("charging", charging);
            obj.put("power_save_mode", powerSave);
            return obj.toString();
        } catch (Throwable ignored) {
            return "{\"level\":100,\"charging\":false,\"power_save_mode\":false}";
        }
    }

    // -- Calendar ----------------------------------------------------------

    public static String listCalendarEvents(Context ctx, double startTs, double endTs) {
        Context resolved = resolveContext(ctx);
        if (resolved == null) {
            return "[]";
        }
        ContentResolver resolver = resolved.getContentResolver();
        JSONArray out = new JSONArray();
        try {
            if (startTs > 0.0 || endTs > 0.0) {
                long beginMs = startTs > 0.0 ? (long) (startTs * 1000.0) : 0L;
                long finishMs = endTs > 0.0
                    ? (long) (endTs * 1000.0)
                    : beginMs + 365L * 24L * 3600L * 1000L;
                Uri.Builder builder = CalendarContract.Instances.CONTENT_URI.buildUpon();
                ContentUris.appendId(builder, beginMs);
                ContentUris.appendId(builder, Math.max(beginMs, finishMs));
                try (Cursor c = resolver.query(
                    builder.build(),
                    new String[]{
                        CalendarContract.Instances.EVENT_ID,
                        CalendarContract.Instances.TITLE,
                        CalendarContract.Instances.BEGIN,
                        CalendarContract.Instances.END,
                        CalendarContract.Instances.DESCRIPTION,
                        CalendarContract.Instances.EVENT_LOCATION,
                    },
                    null,
                    null,
                    CalendarContract.Instances.BEGIN + " ASC"
                )) {
                    if (c != null) {
                        while (c.moveToNext()) {
                            JSONObject obj = new JSONObject();
                            obj.put("event_id", c.getString(0) == null ? "" : c.getString(0));
                            obj.put("title", c.getString(1) == null ? "" : c.getString(1));
                            obj.put("start_ts", c.getLong(2) / 1000.0);
                            obj.put("end_ts", c.getLong(3) / 1000.0);
                            obj.put("description", c.getString(4) == null ? "" : c.getString(4));
                            obj.put("location", c.getString(5) == null ? "" : c.getString(5));
                            out.put(obj);
                        }
                    }
                }
            } else {
                try (Cursor c = resolver.query(
                    CalendarContract.Events.CONTENT_URI,
                    new String[]{
                        CalendarContract.Events._ID,
                        CalendarContract.Events.TITLE,
                        CalendarContract.Events.DTSTART,
                        CalendarContract.Events.DTEND,
                        CalendarContract.Events.DESCRIPTION,
                        CalendarContract.Events.EVENT_LOCATION,
                    },
                    CalendarContract.Events.DELETED + " = 0",
                    null,
                    CalendarContract.Events.DTSTART + " ASC"
                )) {
                    if (c != null) {
                        while (c.moveToNext() && out.length() < 500) {
                            JSONObject obj = new JSONObject();
                            obj.put("event_id", c.getString(0) == null ? "" : c.getString(0));
                            obj.put("title", c.getString(1) == null ? "" : c.getString(1));
                            obj.put("start_ts", c.getLong(2) / 1000.0);
                            obj.put("end_ts", c.getLong(3) / 1000.0);
                            obj.put("description", c.getString(4) == null ? "" : c.getString(4));
                            obj.put("location", c.getString(5) == null ? "" : c.getString(5));
                            out.put(obj);
                        }
                    }
                }
            }
            return out.toString();
        } catch (SecurityException err) {
            Log.w(TAG, "listCalendarEvents denied by READ_CALENDAR permission", err);
            return "[]";
        } catch (Throwable err) {
            Log.w(TAG, "listCalendarEvents failed", err);
            return "[]";
        }
    }

    public static String createCalendarEvent(
        Context ctx,
        String title,
        double startTs,
        double endTs,
        String description,
        String location
    ) {
        Context resolved = resolveContext(ctx);
        if (resolved == null || title == null || title.trim().isEmpty()) {
            return "";
        }
        ContentResolver resolver = resolved.getContentResolver();
        try {
            long calendarId = findWritableCalendarId(resolver);
            if (calendarId < 0) {
                return "";
            }
            ContentValues values = new ContentValues();
            values.put(CalendarContract.Events.CALENDAR_ID, calendarId);
            values.put(CalendarContract.Events.TITLE, title.trim());
            values.put(CalendarContract.Events.DTSTART, (long) (startTs * 1000.0));
            values.put(CalendarContract.Events.DTEND, (long) (Math.max(startTs, endTs) * 1000.0));
            values.put(CalendarContract.Events.EVENT_TIMEZONE, TimeZone.getDefault().getID());
            if (description != null) {
                values.put(CalendarContract.Events.DESCRIPTION, description);
            }
            if (location != null) {
                values.put(CalendarContract.Events.EVENT_LOCATION, location);
            }
            Uri inserted = resolver.insert(CalendarContract.Events.CONTENT_URI, values);
            if (inserted == null) {
                return "";
            }
            String id = inserted.getLastPathSegment();
            return id == null ? "" : id;
        } catch (SecurityException err) {
            Log.w(TAG, "createCalendarEvent denied by WRITE_CALENDAR permission", err);
            return "";
        } catch (Throwable err) {
            Log.w(TAG, "createCalendarEvent failed", err);
            return "";
        }
    }

    private static long findWritableCalendarId(ContentResolver resolver) {
        String selection = CalendarContract.Calendars.CALENDAR_ACCESS_LEVEL + " >= ? AND "
            + CalendarContract.Calendars.VISIBLE + " = 1";
        String[] args = {
            String.valueOf(CalendarContract.Calendars.CAL_ACCESS_CONTRIBUTOR),
        };
        try (Cursor c = resolver.query(
            CalendarContract.Calendars.CONTENT_URI,
            new String[]{
                CalendarContract.Calendars._ID,
                CalendarContract.Calendars.IS_PRIMARY,
            },
            selection,
            args,
            CalendarContract.Calendars.IS_PRIMARY + " DESC, "
                + CalendarContract.Calendars._ID + " ASC"
        )) {
            if (c != null && c.moveToFirst()) {
                return c.getLong(0);
            }
        }
        return -1L;
    }
}
