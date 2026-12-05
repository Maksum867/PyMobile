package org.pymobile.app.services;

import android.app.Activity;
import android.content.Context;
import android.nfc.NdefMessage;
import android.nfc.NdefRecord;
import android.nfc.NfcAdapter;
import android.nfc.Tag;
import android.nfc.tech.Ndef;
import android.nfc.tech.NdefFormatable;
import android.util.Log;
import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Android NFC ReaderMode NDEF tag reader and writer (API 24+).
 */
public final class NfcService {
    private static final String TAG = "pymobile";
    private static final int READER_FLAGS =
        NfcAdapter.FLAG_READER_NFC_A
            | NfcAdapter.FLAG_READER_NFC_B
            | NfcAdapter.FLAG_READER_NFC_F
            | NfcAdapter.FLAG_READER_NFC_V
            | NfcAdapter.FLAG_READER_NFC_BARCODE;

    private static volatile CountDownLatch activeWaitLatch;
    private static volatile boolean continuousListening;

    private NfcService() {}

    public static boolean isAvailable(Context ctx) {
        Context target = ctx != null ? ctx : ServiceBridge.currentActivity();
        if (target == null) {
            return false;
        }
        NfcAdapter adapter = NfcAdapter.getDefaultAdapter(target);
        return adapter != null && adapter.isEnabled();
    }

    public static boolean startListening(Context ctx) {
        final Activity activity = ctx instanceof Activity ? (Activity) ctx : ServiceBridge.currentActivity();
        if (activity == null || activity.isFinishing() || activity.isDestroyed()) {
            return false;
        }
        final NfcAdapter adapter = NfcAdapter.getDefaultAdapter(activity);
        if (adapter == null || !adapter.isEnabled()) {
            return false;
        }
        continuousListening = true;
        final NfcAdapter.ReaderCallback callback = new NfcAdapter.ReaderCallback() {
            @Override
            public void onTagDiscovered(Tag tag) {
                String json = parseTag(tag);
                if (!json.isEmpty()) {
                    ServiceBridge.dispatchEvent("", "nfc_tag", json);
                }
            }
        };
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    adapter.enableReaderMode(activity, callback, READER_FLAGS, null);
                } catch (Throwable err) {
                    Log.w(TAG, "NFC enableReaderMode failed", err);
                    continuousListening = false;
                }
            }
        });
        return true;
    }

    public static boolean stopListening(Context ctx) {
        continuousListening = false;
        Activity activity = ctx instanceof Activity ? (Activity) ctx : ServiceBridge.currentActivity();
        disableReaderMode(activity);
        return true;
    }

    public static String readTag(Context ctx, double timeoutSeconds) {
        final Activity activity = ctx instanceof Activity ? (Activity) ctx : ServiceBridge.currentActivity();
        if (activity == null || activity.isFinishing() || activity.isDestroyed()) {
            return "";
        }
        final NfcAdapter adapter = NfcAdapter.getDefaultAdapter(activity);
        if (adapter == null || !adapter.isEnabled()) {
            return "";
        }
        long waitMs = Math.max(500L, Math.min(85_000L, (long) (timeoutSeconds * 1000.0)));
        final CountDownLatch latch = new CountDownLatch(1);
        final AtomicReference<String> result = new AtomicReference<>("");
        activeWaitLatch = latch;

        final NfcAdapter.ReaderCallback callback = new NfcAdapter.ReaderCallback() {
            @Override
            public void onTagDiscovered(Tag tag) {
                String json = parseTag(tag);
                if (!json.isEmpty()) {
                    result.set(json);
                    ServiceBridge.dispatchEvent("", "nfc_tag", json);
                    latch.countDown();
                }
            }
        };

        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    adapter.enableReaderMode(activity, callback, READER_FLAGS, null);
                } catch (Throwable err) {
                    Log.w(TAG, "NFC readTag enableReaderMode failed", err);
                    latch.countDown();
                }
            }
        });

        try {
            latch.await(waitMs, TimeUnit.MILLISECONDS);
        } catch (InterruptedException err) {
            Thread.currentThread().interrupt();
        } finally {
            activeWaitLatch = null;
            if (continuousListening) {
                startListening(activity);
            } else {
                disableReaderMode(activity);
            }
        }
        return result.get();
    }

    public static boolean writeText(Context ctx, final String text, final String language) {
        if (text == null || text.isEmpty()) {
            return false;
        }
        final Activity activity = ctx instanceof Activity ? (Activity) ctx : ServiceBridge.currentActivity();
        if (activity == null || activity.isFinishing() || activity.isDestroyed()) {
            return false;
        }
        final NfcAdapter adapter = NfcAdapter.getDefaultAdapter(activity);
        if (adapter == null || !adapter.isEnabled()) {
            return false;
        }
        final String lang = (language == null || language.trim().isEmpty()) ? "en" : language.trim();
        final NdefMessage message = new NdefMessage(
            new NdefRecord[]{NdefRecord.createTextRecord(lang, text)}
        );
        final CountDownLatch latch = new CountDownLatch(1);
        final AtomicBoolean success = new AtomicBoolean(false);
        activeWaitLatch = latch;

        final NfcAdapter.ReaderCallback callback = new NfcAdapter.ReaderCallback() {
            @Override
            public void onTagDiscovered(Tag tag) {
                success.set(writeMessageToTag(tag, message));
                latch.countDown();
            }
        };

        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    adapter.enableReaderMode(activity, callback, READER_FLAGS, null);
                } catch (Throwable err) {
                    Log.w(TAG, "NFC writeText enableReaderMode failed", err);
                    latch.countDown();
                }
            }
        });

        try {
            latch.await(15, TimeUnit.SECONDS);
        } catch (InterruptedException err) {
            Thread.currentThread().interrupt();
        } finally {
            activeWaitLatch = null;
            if (continuousListening) {
                startListening(activity);
            } else {
                disableReaderMode(activity);
            }
        }
        return success.get();
    }

    /** Called on Activity resume to re-arm continuous NFC reader mode if active. */
    public static void resumeIfListening() {
        if (continuousListening) {
            startListening(ServiceBridge.currentActivity());
        }
    }

    /** Called on Activity pause/destroy to disable reader mode and release waiters. */
    public static void cancelPending() {
        CountDownLatch latch = activeWaitLatch;
        if (latch != null) {
            latch.countDown();
        }
        disableReaderMode(ServiceBridge.currentActivity());
    }

    private static void disableReaderMode(final Activity activity) {
        if (activity == null) {
            return;
        }
        final NfcAdapter adapter = NfcAdapter.getDefaultAdapter(activity);
        if (adapter == null) {
            return;
        }
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    adapter.disableReaderMode(activity);
                } catch (Throwable ignored) {
                }
            }
        });
    }

    private static boolean writeMessageToTag(Tag tag, NdefMessage message) {
        if (tag == null) {
            return false;
        }
        Ndef ndef = Ndef.get(tag);
        if (ndef != null) {
            try {
                ndef.connect();
                if (!ndef.isWritable()) {
                    return false;
                }
                int size = message.toByteArray().length;
                if (ndef.getMaxSize() < size) {
                    return false;
                }
                ndef.writeNdefMessage(message);
                return true;
            } catch (Throwable err) {
                Log.w(TAG, "NFC NDEF write failed", err);
                return false;
            } finally {
                try {
                    ndef.close();
                } catch (Throwable ignored) {
                }
            }
        }
        NdefFormatable formatable = NdefFormatable.get(tag);
        if (formatable != null) {
            try {
                formatable.connect();
                formatable.format(message);
                return true;
            } catch (Throwable err) {
                Log.w(TAG, "NFC NdefFormatable write failed", err);
                return false;
            } finally {
                try {
                    formatable.close();
                } catch (Throwable ignored) {
                }
            }
        }
        return false;
    }

    private static String parseTag(Tag tag) {
        if (tag == null) {
            return "";
        }
        try {
            JSONObject obj = new JSONObject();
            obj.put("tag_id", toHex(tag.getId()));
            JSONArray techs = new JSONArray();
            String[] techList = tag.getTechList();
            if (techList != null) {
                for (String t : techList) {
                    techs.put(t);
                }
            }
            obj.put("tech_list", techs);

            JSONArray recordsArr = new JSONArray();
            Ndef ndef = Ndef.get(tag);
            if (ndef != null) {
                NdefMessage msg = null;
                try {
                    ndef.connect();
                    msg = ndef.getNdefMessage();
                } catch (Throwable ignored) {
                    msg = ndef.getCachedNdefMessage();
                } finally {
                    try {
                        ndef.close();
                    } catch (Throwable ignored) {
                    }
                }
                if (msg != null) {
                    for (NdefRecord rec : msg.getRecords()) {
                        JSONObject r = new JSONObject();
                        r.put("tnf", tnfName(rec.getTnf()));
                        r.put("record_type", new String(rec.getType(), StandardCharsets.US_ASCII));
                        byte[] payload = rec.getPayload();
                        String text = decodeRecordText(rec, payload);
                        r.put("text", text);
                        r.put("payload", text);
                        recordsArr.put(r);
                    }
                }
            }
            obj.put("records", recordsArr);
            return obj.toString();
        } catch (Throwable err) {
            Log.w(TAG, "NFC parseTag failed", err);
            return "";
        }
    }

    private static String decodeRecordText(NdefRecord rec, byte[] payload) {
        if (payload == null || payload.length == 0) {
            return "";
        }
        if (rec.getTnf() == NdefRecord.TNF_WELL_KNOWN
            && java.util.Arrays.equals(rec.getType(), NdefRecord.RTD_TEXT)) {
            int status = payload[0] & 0xFF;
            boolean utf16 = (status & 0x80) != 0;
            int langLen = status & 0x3F;
            if (1 + langLen <= payload.length) {
                Charset charset = utf16 ? StandardCharsets.UTF_16 : StandardCharsets.UTF_8;
                return new String(payload, 1 + langLen, payload.length - 1 - langLen, charset);
            }
        }
        if (rec.toUri() != null) {
            return rec.toUri().toString();
        }
        return new String(payload, StandardCharsets.UTF_8);
    }

    private static String tnfName(short tnf) {
        switch (tnf) {
            case NdefRecord.TNF_EMPTY:
                return "empty";
            case NdefRecord.TNF_WELL_KNOWN:
                return "well_known";
            case NdefRecord.TNF_MIME_MEDIA:
                return "mime_media";
            case NdefRecord.TNF_ABSOLUTE_URI:
                return "absolute_uri";
            case NdefRecord.TNF_EXTERNAL_TYPE:
                return "external_type";
            default:
                return "unknown";
        }
    }

    private static String toHex(byte[] bytes) {
        if (bytes == null || bytes.length == 0) {
            return "";
        }
        StringBuilder sb = new StringBuilder(bytes.length * 2);
        for (byte b : bytes) {
            sb.append(String.format(Locale.ROOT, "%02X", b & 0xFF));
        }
        return sb.toString();
    }
}
