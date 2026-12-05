package org.pymobile.app.services;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.PersistableBundle;
import android.util.Log;
import java.util.List;
import java.util.Map;
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Pure-framework {@link JobService} backing OS-scheduled one-off and periodic
 * background tasks via Android {@link JobScheduler} (API 24+, no AndroidX
 * WorkManager dependency required).
 *
 * <p>When a job fires while Python is live, a {@code "background_task"} event
 * is dispatched directly. When the process was woken in the background without
 * a running Python interpreter, the trigger record is stored in
 * {@link SharedPreferences} so the app can process it on next start via
 * {@link #drainPending(Context)}.
 */
public final class PyMobileBackgroundJobService extends JobService {
    private static final String TAG = "pymobile";
    private static final String PREFS_TASKS = "pymobile-bg-tasks";
    private static final String PREFS_PENDING = "pymobile-bg-pending";
    private static final String KEY_TASK_ID = "task_id";
    private static final String KEY_PAYLOAD = "payload";
    private static final String KEY_PERIODIC = "periodic";
    private static final long MIN_PERIODIC_MS = 15L * 60L * 1000L;

    @Override
    public boolean onStartJob(JobParameters params) {
        PersistableBundle extras = params.getExtras();
        String taskId = extras.getString(KEY_TASK_ID, "");
        String payload = extras.getString(KEY_PAYLOAD, "{}");
        boolean periodic = extras.getInt(KEY_PERIODIC, 0) != 0;
        double firedAt = System.currentTimeMillis() / 1000.0;
        try {
            JSONObject event = new JSONObject();
            event.put("task_id", taskId);
            event.put("periodic", periodic);
            event.put("payload", payload == null || payload.isEmpty() ? new JSONObject() : new JSONObject(payload));
            event.put("timestamp", firedAt);
            String json = event.toString();

            boolean dispatched = isPythonRunning();
            if (dispatched) {
                ServiceBridge.dispatchEvent("", "background_task", json);
            } else {
                appendPending(getApplicationContext(), json);
            }
            if (!periodic && !taskId.isEmpty()) {
                getApplicationContext()
                    .getSharedPreferences(PREFS_TASKS, Context.MODE_PRIVATE)
                    .edit()
                    .remove(taskId)
                    .apply();
            }
        } catch (Throwable err) {
            Log.w(TAG, "background job failed for " + taskId, err);
        }
        // Work has been handed off synchronously; no extra background thread held.
        return false;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        return false;
    }

    public static boolean schedule(
        Context ctx,
        String taskId,
        long intervalMs,
        long delayMs,
        boolean periodic,
        boolean requiresNetwork,
        boolean requiresUnmetered,
        boolean requiresCharging,
        boolean requiresBatteryNotLow,
        boolean persisted,
        String payloadJson
    ) {
        Context appCtx = resolveContext(ctx);
        if (appCtx == null || taskId == null || taskId.trim().isEmpty()) {
            return false;
        }
        String cleanId = taskId.trim();
        JobScheduler scheduler = (JobScheduler) appCtx.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        if (scheduler == null) {
            return false;
        }
        int jobId = jobIdFor(cleanId);
        PersistableBundle extras = new PersistableBundle();
        extras.putString(KEY_TASK_ID, cleanId);
        extras.putString(KEY_PAYLOAD, payloadJson == null || payloadJson.isEmpty() ? "{}" : payloadJson);
        extras.putInt(KEY_PERIODIC, periodic ? 1 : 0);

        ComponentName component = new ComponentName(appCtx, PyMobileBackgroundJobService.class);
        JobInfo.Builder builder = new JobInfo.Builder(jobId, component).setExtras(extras);

        if (periodic) {
            long effectiveInterval = Math.max(MIN_PERIODIC_MS, intervalMs);
            builder.setPeriodic(effectiveInterval);
        } else if (delayMs > 0) {
            builder.setMinimumLatency(delayMs);
        }

        if (requiresUnmetered) {
            builder.setRequiredNetworkType(JobInfo.NETWORK_TYPE_UNMETERED);
        } else if (requiresNetwork) {
            builder.setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY);
        } else {
            builder.setRequiredNetworkType(JobInfo.NETWORK_TYPE_NONE);
        }
        builder.setRequiresCharging(requiresCharging);
        if (Build.VERSION.SDK_INT >= 26) {
            builder.setRequiresBatteryNotLow(requiresBatteryNotLow);
        }
        if (persisted) {
            try {
                builder.setPersisted(true);
            } catch (IllegalArgumentException ignored) {
                // Missing RECEIVE_BOOT_COMPLETED permission falls back to non-persisted.
                persisted = false;
            }
        }

        try {
            int res = scheduler.schedule(builder.build());
            if (res != JobScheduler.RESULT_SUCCESS) {
                return false;
            }
            JSONObject meta = new JSONObject();
            meta.put("task_id", cleanId);
            meta.put("job_id", jobId);
            meta.put("periodic", periodic);
            meta.put("interval_s", periodic ? Math.max(MIN_PERIODIC_MS, intervalMs) / 1000.0 : 0.0);
            meta.put("delay_s", periodic ? 0.0 : Math.max(0L, delayMs) / 1000.0);
            meta.put("requires_network", requiresNetwork || requiresUnmetered);
            meta.put("requires_unmetered", requiresUnmetered);
            meta.put("requires_charging", requiresCharging);
            meta.put("requires_battery_not_low", requiresBatteryNotLow);
            meta.put("persisted", persisted);
            meta.put("payload", payloadJson == null || payloadJson.isEmpty() ? new JSONObject() : new JSONObject(payloadJson));
            appCtx.getSharedPreferences(PREFS_TASKS, Context.MODE_PRIVATE)
                .edit()
                .putString(cleanId, meta.toString())
                .apply();
            return true;
        } catch (Throwable err) {
            Log.w(TAG, "JobScheduler.schedule failed for " + cleanId, err);
            return false;
        }
    }

    public static boolean cancel(Context ctx, String taskId) {
        Context appCtx = resolveContext(ctx);
        if (appCtx == null || taskId == null || taskId.trim().isEmpty()) {
            return false;
        }
        String cleanId = taskId.trim();
        JobScheduler scheduler = (JobScheduler) appCtx.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        if (scheduler != null) {
            scheduler.cancel(jobIdFor(cleanId));
        }
        SharedPreferences prefs = appCtx.getSharedPreferences(PREFS_TASKS, Context.MODE_PRIVATE);
        boolean existed = prefs.contains(cleanId);
        prefs.edit().remove(cleanId).apply();
        return existed;
    }

    public static boolean cancelAll(Context ctx) {
        Context appCtx = resolveContext(ctx);
        if (appCtx == null) {
            return false;
        }
        JobScheduler scheduler = (JobScheduler) appCtx.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        if (scheduler != null) {
            scheduler.cancelAll();
        }
        appCtx.getSharedPreferences(PREFS_TASKS, Context.MODE_PRIVATE).edit().clear().apply();
        return true;
    }

    public static String listScheduled(Context ctx) {
        Context appCtx = resolveContext(ctx);
        if (appCtx == null) {
            return "[]";
        }
        JSONArray out = new JSONArray();
        try {
            JobScheduler scheduler = (JobScheduler) appCtx.getSystemService(Context.JOB_SCHEDULER_SERVICE);
            SharedPreferences prefs = appCtx.getSharedPreferences(PREFS_TASKS, Context.MODE_PRIVATE);
            java.util.HashSet<Integer> liveIds = new java.util.HashSet<>();
            if (scheduler != null) {
                List<JobInfo> jobs = scheduler.getAllPendingJobs();
                if (jobs != null) {
                    for (JobInfo info : jobs) {
                        liveIds.add(info.getId());
                    }
                }
            }
            Map<String, ?> all = prefs.getAll();
            SharedPreferences.Editor cleanup = prefs.edit();
            boolean dirty = false;
            for (Map.Entry<String, ?> entry : all.entrySet()) {
                Object raw = entry.getValue();
                if (!(raw instanceof String)) {
                    continue;
                }
                JSONObject meta = new JSONObject((String) raw);
                int jid = meta.optInt("job_id", jobIdFor(entry.getKey()));
                if (!liveIds.isEmpty() && !liveIds.contains(jid)) {
                    cleanup.remove(entry.getKey());
                    dirty = true;
                    continue;
                }
                out.put(meta);
            }
            if (dirty) {
                cleanup.apply();
            }
        } catch (Throwable err) {
            Log.w(TAG, "listScheduled failed", err);
        }
        return out.toString();
    }

    public static String drainPending(Context ctx) {
        Context appCtx = resolveContext(ctx);
        if (appCtx == null) {
            return "[]";
        }
        SharedPreferences prefs = appCtx.getSharedPreferences(PREFS_PENDING, Context.MODE_PRIVATE);
        String raw = prefs.getString("events", "[]");
        prefs.edit().remove("events").apply();
        return raw == null || raw.isEmpty() ? "[]" : raw;
    }

    private static synchronized void appendPending(Context appCtx, String eventJson) {
        try {
            SharedPreferences prefs = appCtx.getSharedPreferences(PREFS_PENDING, Context.MODE_PRIVATE);
            JSONArray arr = new JSONArray(prefs.getString("events", "[]"));
            arr.put(new JSONObject(eventJson));
            // Bound persisted queue so repeated background wakeups never grow unbounded.
            while (arr.length() > 100) {
                arr.remove(0);
            }
            prefs.edit().putString("events", arr.toString()).apply();
        } catch (Throwable ignored) {
        }
    }

    private static boolean isPythonRunning() {
        try {
            Class<?> runtime = Class.forName("org.pymobile.app.PythonRuntime");
            Object result = runtime.getDeclaredMethod("isRunning").invoke(null);
            return Boolean.TRUE.equals(result);
        } catch (Throwable ignored) {
            return ServiceBridge.currentActivity() != null;
        }
    }

    private static int jobIdFor(String taskId) {
        // Reserve stable positive range [100000, 1000000000) to avoid collisions.
        return 100000 + (taskId.hashCode() & 0x1FFFFFFF);
    }

    private static Context resolveContext(Context ctx) {
        if (ctx != null) {
            return ctx.getApplicationContext();
        }
        Context act = ServiceBridge.currentActivity();
        return act == null ? null : act.getApplicationContext();
    }
}
