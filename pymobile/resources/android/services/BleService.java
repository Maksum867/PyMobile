package org.pymobile.app.services;

import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothGatt;
import android.bluetooth.BluetoothGattCallback;
import android.bluetooth.BluetoothGattCharacteristic;
import android.bluetooth.BluetoothGattService;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothProfile;
import android.bluetooth.le.BluetoothLeScanner;
import android.bluetooth.le.ScanCallback;
import android.bluetooth.le.ScanFilter;
import android.bluetooth.le.ScanRecord;
import android.bluetooth.le.ScanResult;
import android.bluetooth.le.ScanSettings;
import android.content.Context;
import android.os.Build;
import android.os.ParcelUuid;
import android.util.Base64;
import android.util.Log;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Android Bluetooth Low Energy (BLE) scanner and GATT client using the platform
 * {@code android.bluetooth.le} and {@link BluetoothGatt} APIs (API 24+).
 */
public final class BleService {
    private static final String TAG = "pymobile";
    private static final ConcurrentHashMap<String, GattSession> sessions =
        new ConcurrentHashMap<>();
    private static final ConcurrentHashMap<String, JSONObject> discovered =
        new ConcurrentHashMap<>();

    private static volatile Context appContext;
    private static ScanCallback activeScanCallback;
    private static BluetoothLeScanner activeScanner;

    private static final class GattSession {
        final String address;
        volatile BluetoothGatt gatt;
        final CountDownLatch readyLatch = new CountDownLatch(1);
        final AtomicBoolean connected = new AtomicBoolean(false);
        final Object ioLock = new Object();
        volatile CountDownLatch readLatch;
        final AtomicReference<byte[]> readValue = new AtomicReference<>(new byte[0]);
        volatile CountDownLatch writeLatch;
        final AtomicBoolean writeOk = new AtomicBoolean(false);

        GattSession(String address) {
            this.address = address;
        }

        void releaseWaiters() {
            readyLatch.countDown();
            CountDownLatch rl = readLatch;
            if (rl != null) {
                rl.countDown();
            }
            CountDownLatch wl = writeLatch;
            if (wl != null) {
                wl.countDown();
            }
        }
    }

    private BleService() {}

    private static BluetoothAdapter adapter(Context ctx) {
        Context resolved = ctx != null ? ctx.getApplicationContext() : appContext;
        if (resolved == null) {
            return null;
        }
        appContext = resolved;
        BluetoothManager bm = (BluetoothManager) resolved.getSystemService(Context.BLUETOOTH_SERVICE);
        return bm == null ? null : bm.getAdapter();
    }

    public static boolean isAvailable(Context ctx) {
        try {
            BluetoothAdapter bt = adapter(ctx);
            return bt != null && bt.isEnabled();
        } catch (Throwable ignored) {
            return false;
        }
    }

    public static synchronized String startScan(Context ctx, String serviceUuidsJson) {
        BluetoothAdapter bt = adapter(ctx);
        if (bt == null || !bt.isEnabled()) {
            return "[]";
        }
        BluetoothLeScanner scanner = bt.getBluetoothLeScanner();
        if (scanner == null) {
            return "[]";
        }
        stopScan(ctx);
        discovered.clear();

        List<ScanFilter> filters = new ArrayList<>();
        if (serviceUuidsJson != null && !serviceUuidsJson.trim().isEmpty()) {
            try {
                JSONArray arr = new JSONArray(serviceUuidsJson);
                for (int i = 0; i < arr.length(); i++) {
                    String raw = arr.optString(i, "").trim();
                    if (!raw.isEmpty()) {
                        filters.add(
                            new ScanFilter.Builder()
                                .setServiceUuid(ParcelUuid.fromString(raw))
                                .build()
                        );
                    }
                }
            } catch (Throwable err) {
                Log.w(TAG, "BleService: ignoring invalid service UUID filter", err);
            }
        }

        ScanSettings settings = new ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
            .build();

        ScanCallback callback = new ScanCallback() {
            @Override
            public void onScanResult(int callbackType, ScanResult result) {
                emitScanResult(result);
            }

            @Override
            public void onBatchScanResults(List<ScanResult> results) {
                if (results == null) {
                    return;
                }
                for (ScanResult r : results) {
                    emitScanResult(r);
                }
            }

            @Override
            public void onScanFailed(int errorCode) {
                Log.w(TAG, "BLE scan failed with errorCode=" + errorCode);
            }
        };

        try {
            scanner.startScan(filters, settings, callback);
            activeScanner = scanner;
            activeScanCallback = callback;
        } catch (SecurityException err) {
            Log.w(TAG, "BLE startScan denied by runtime permission", err);
            return "[]";
        } catch (Throwable err) {
            Log.w(TAG, "BLE startScan failed", err);
            return "[]";
        }

        JSONArray initial = new JSONArray();
        for (JSONObject obj : discovered.values()) {
            initial.put(obj);
        }
        return initial.toString();
    }

    public static synchronized boolean stopScan(Context ctx) {
        if (activeScanCallback == null || activeScanner == null) {
            return false;
        }
        try {
            activeScanner.stopScan(activeScanCallback);
            return true;
        } catch (SecurityException | IllegalStateException ignored) {
            return false;
        } finally {
            activeScanCallback = null;
            activeScanner = null;
        }
    }

    public static boolean connect(Context ctx, String address) {
        if (address == null || address.trim().isEmpty()) {
            return false;
        }
        String key = address.trim().toUpperCase(Locale.ROOT);
        BluetoothAdapter bt = adapter(ctx);
        if (bt == null || !bt.isEnabled()) {
            return false;
        }
        GattSession existing = sessions.get(key);
        if (existing != null && existing.connected.get() && existing.gatt != null) {
            return true;
        }
        disconnect(ctx, key);

        BluetoothDevice device;
        try {
            device = bt.getRemoteDevice(key);
        } catch (IllegalArgumentException err) {
            Log.w(TAG, "Invalid BLE address: " + key);
            return false;
        }

        final GattSession session = new GattSession(key);
        sessions.put(key, session);
        BluetoothGattCallback callback = new BluetoothGattCallback() {
            @Override
            public void onConnectionStateChange(BluetoothGatt gatt, int status, int newState) {
                if (status == BluetoothGatt.GATT_SUCCESS
                    && newState == BluetoothProfile.STATE_CONNECTED) {
                    session.connected.set(true);
                    try {
                        if (!gatt.discoverServices()) {
                            session.readyLatch.countDown();
                        }
                    } catch (SecurityException ignored) {
                        session.connected.set(false);
                        session.readyLatch.countDown();
                    }
                } else if (newState == BluetoothProfile.STATE_DISCONNECTED
                    || status != BluetoothGatt.GATT_SUCCESS) {
                    session.connected.set(false);
                    session.releaseWaiters();
                    sessions.remove(session.address, session);
                    try {
                        gatt.close();
                    } catch (Throwable ignored) {
                    }
                }
            }

            @Override
            public void onServicesDiscovered(BluetoothGatt gatt, int status) {
                session.readyLatch.countDown();
            }

            @Override
            public void onCharacteristicRead(
                BluetoothGatt gatt,
                BluetoothGattCharacteristic characteristic,
                byte[] value,
                int status
            ) {
                session.readValue.set(
                    status == BluetoothGatt.GATT_SUCCESS && value != null ? value : new byte[0]
                );
                CountDownLatch rl = session.readLatch;
                if (rl != null) {
                    rl.countDown();
                }
            }

            @Override
            @SuppressWarnings("deprecation")
            public void onCharacteristicRead(
                BluetoothGatt gatt,
                BluetoothGattCharacteristic characteristic,
                int status
            ) {
                byte[] value = status == BluetoothGatt.GATT_SUCCESS
                    ? characteristic.getValue()
                    : new byte[0];
                session.readValue.set(value == null ? new byte[0] : value);
                CountDownLatch rl = session.readLatch;
                if (rl != null) {
                    rl.countDown();
                }
            }

            @Override
            public void onCharacteristicWrite(
                BluetoothGatt gatt,
                BluetoothGattCharacteristic characteristic,
                int status
            ) {
                session.writeOk.set(status == BluetoothGatt.GATT_SUCCESS);
                CountDownLatch wl = session.writeLatch;
                if (wl != null) {
                    wl.countDown();
                }
            }
        };

        try {
            session.gatt = device.connectGatt(
                appContext,
                false,
                callback,
                BluetoothDevice.TRANSPORT_LE
            );
        } catch (SecurityException err) {
            Log.w(TAG, "BLE connect denied by runtime permission", err);
            sessions.remove(key, session);
            return false;
        }
        if (session.gatt == null) {
            sessions.remove(key, session);
            return false;
        }

        try {
            session.readyLatch.await(15, TimeUnit.SECONDS);
        } catch (InterruptedException err) {
            Thread.currentThread().interrupt();
        }
        if (!session.connected.get()) {
            disconnect(ctx, key);
            return false;
        }
        return true;
    }

    public static boolean disconnect(Context ctx, String address) {
        if (address == null || address.trim().isEmpty()) {
            return false;
        }
        String key = address.trim().toUpperCase(Locale.ROOT);
        GattSession session = sessions.remove(key);
        if (session == null) {
            return false;
        }
        session.connected.set(false);
        session.releaseWaiters();
        BluetoothGatt gatt = session.gatt;
        session.gatt = null;
        if (gatt != null) {
            try {
                gatt.disconnect();
            } catch (Throwable ignored) {
            }
            try {
                gatt.close();
            } catch (Throwable ignored) {
            }
        }
        return true;
    }

    public static String readCharacteristic(
        Context ctx,
        String address,
        String serviceUuid,
        String charUuid
    ) {
        GattSession session = activeSession(address);
        if (session == null) {
            return "";
        }
        BluetoothGattCharacteristic ch = findCharacteristic(session.gatt, serviceUuid, charUuid);
        if (ch == null) {
            return "";
        }
        synchronized (session.ioLock) {
            session.readValue.set(new byte[0]);
            CountDownLatch latch = new CountDownLatch(1);
            session.readLatch = latch;
            try {
                if (!session.gatt.readCharacteristic(ch)) {
                    return "";
                }
                latch.await(10, TimeUnit.SECONDS);
            } catch (SecurityException err) {
                Log.w(TAG, "BLE readCharacteristic denied", err);
                return "";
            } catch (InterruptedException err) {
                Thread.currentThread().interrupt();
                return "";
            } finally {
                session.readLatch = null;
            }
            byte[] data = session.readValue.get();
            return data == null || data.length == 0
                ? ""
                : Base64.encodeToString(data, Base64.NO_WRAP);
        }
    }

    @SuppressWarnings("deprecation")
    public static boolean writeCharacteristic(
        Context ctx,
        String address,
        String serviceUuid,
        String charUuid,
        String dataBase64,
        boolean withResponse
    ) {
        GattSession session = activeSession(address);
        if (session == null) {
            return false;
        }
        BluetoothGattCharacteristic ch = findCharacteristic(session.gatt, serviceUuid, charUuid);
        if (ch == null) {
            return false;
        }
        byte[] payload;
        try {
            payload = dataBase64 == null || dataBase64.isEmpty()
                ? new byte[0]
                : Base64.decode(dataBase64, Base64.DEFAULT);
        } catch (IllegalArgumentException err) {
            return false;
        }
        int writeType = withResponse
            ? BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
            : BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE;

        synchronized (session.ioLock) {
            session.writeOk.set(false);
            CountDownLatch latch = new CountDownLatch(1);
            session.writeLatch = latch;
            try {
                boolean started;
                if (Build.VERSION.SDK_INT >= 33) {
                    int code = session.gatt.writeCharacteristic(ch, payload, writeType);
                    started = code == android.bluetooth.BluetoothStatusCodes.SUCCESS;
                } else {
                    ch.setWriteType(writeType);
                    ch.setValue(payload);
                    started = session.gatt.writeCharacteristic(ch);
                }
                if (!started) {
                    return false;
                }
                if (!withResponse) {
                    return true;
                }
                latch.await(10, TimeUnit.SECONDS);
                return session.writeOk.get();
            } catch (SecurityException err) {
                Log.w(TAG, "BLE writeCharacteristic denied", err);
                return false;
            } catch (InterruptedException err) {
                Thread.currentThread().interrupt();
                return false;
            } finally {
                session.writeLatch = null;
            }
        }
    }

    private static GattSession activeSession(String address) {
        if (address == null || address.trim().isEmpty()) {
            return null;
        }
        GattSession session = sessions.get(address.trim().toUpperCase(Locale.ROOT));
        return session != null && session.connected.get() && session.gatt != null ? session : null;
    }

    private static BluetoothGattCharacteristic findCharacteristic(
        BluetoothGatt gatt,
        String serviceUuid,
        String charUuid
    ) {
        if (gatt == null || serviceUuid == null || charUuid == null) {
            return null;
        }
        try {
            BluetoothGattService svc = gatt.getService(UUID.fromString(serviceUuid.trim()));
            if (svc == null) {
                return null;
            }
            return svc.getCharacteristic(UUID.fromString(charUuid.trim()));
        } catch (IllegalArgumentException ignored) {
            return null;
        }
    }

    private static void emitScanResult(ScanResult result) {
        if (result == null || result.getDevice() == null) {
            return;
        }
        try {
            BluetoothDevice dev = result.getDevice();
            String addr = dev.getAddress();
            if (addr == null || addr.isEmpty()) {
                return;
            }
            String name = "";
            ScanRecord rec = result.getScanRecord();
            if (rec != null && rec.getDeviceName() != null) {
                name = rec.getDeviceName();
            } else {
                try {
                    String devName = dev.getName();
                    if (devName != null) {
                        name = devName;
                    }
                } catch (SecurityException ignored) {
                }
            }
            JSONArray uuids = new JSONArray();
            if (rec != null && rec.getServiceUuids() != null) {
                for (ParcelUuid pu : rec.getServiceUuids()) {
                    if (pu != null) {
                        uuids.put(pu.toString());
                    }
                }
            }
            JSONObject obj = new JSONObject();
            obj.put("address", addr);
            obj.put("name", name);
            obj.put("rssi", result.getRssi());
            obj.put("service_uuids", uuids);
            discovered.put(addr, obj);
            ServiceBridge.dispatchEvent("", "ble_scan", obj.toString());
        } catch (Throwable ignored) {
        }
    }
}
