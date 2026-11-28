package org.pymobile.app.services;

import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothManager;
import android.content.Context;

public final class BleService {
    private BleService() {}

    public static boolean isAvailable(Context ctx) {
        BluetoothManager bm = (BluetoothManager) ctx.getSystemService(Context.BLUETOOTH_SERVICE);
        if (bm == null) return false;
        BluetoothAdapter adapter = bm.getAdapter();
        return adapter != null && adapter.isEnabled();
    }

    public static String startScan(Context ctx, String serviceUuidsJson) {
        return "[]";
    }

    public static boolean stopScan(Context ctx) {
        return isAvailable(ctx);
    }

    public static boolean connect(Context ctx, String address) {
        return isAvailable(ctx) && address != null && !address.isEmpty();
    }

    public static boolean disconnect(Context ctx, String address) {
        return true;
    }

    public static String readCharacteristic(Context ctx, String address, String serviceUuid, String charUuid) {
        return "";
    }

    public static boolean writeCharacteristic(
            Context ctx, String address, String serviceUuid, String charUuid, String dataBase64, boolean withResponse) {
        return isAvailable(ctx);
    }
}
