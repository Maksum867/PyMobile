package org.pymobile.app.services;

import android.content.Context;
import android.nfc.NfcAdapter;

public final class NfcService {
    private NfcService() {}

    public static boolean isAvailable(Context ctx) {
        NfcAdapter adapter = NfcAdapter.getDefaultAdapter(ctx);
        return adapter != null && adapter.isEnabled();
    }

    public static String readTag(Context ctx, double timeoutSeconds) {
        return "";
    }

    public static boolean writeText(Context ctx, String text, String language) {
        return isAvailable(ctx) && text != null && !text.isEmpty();
    }
}
