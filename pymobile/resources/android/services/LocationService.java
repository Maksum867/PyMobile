package org.pymobile.app.services;

import android.app.Activity;
import android.content.Context;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.os.Build;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.os.Looper;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.Consumer;
import org.json.JSONObject;

/**
 * Android LocationManager integration for single fresh fixes and continuous
 * updates across API 24–36.
 */
public final class LocationService {
    private static final long FRESH_CACHE_MS = 30_000L;
    private static LocationListener activeListener;
    /** Application context (never the Activity) so stopUpdates works during teardown. */
    private static Context appContext;

    private LocationService() {}

    private static Context resolveContext() {
        Activity activity = ServiceBridge.currentActivity();
        if (activity != null) {
            appContext = activity.getApplicationContext();
            return appContext;
        }
        return appContext;
    }

    public static boolean isEnabled() {
        Context ctx = resolveContext();
        if (ctx == null) {
            return false;
        }
        LocationManager lm = (LocationManager) ctx.getSystemService(Context.LOCATION_SERVICE);
        if (lm == null) {
            return false;
        }
        if (Build.VERSION.SDK_INT >= 28) {
            return lm.isLocationEnabled();
        }
        return lm.isProviderEnabled(LocationManager.GPS_PROVIDER)
            || lm.isProviderEnabled(LocationManager.NETWORK_PROVIDER);
    }

    @SuppressWarnings("deprecation")
    public static String getCurrent(String accuracy, double timeoutSeconds) {
        Context ctx = resolveContext();
        if (ctx == null) {
            return "";
        }
        LocationManager lm = (LocationManager) ctx.getSystemService(Context.LOCATION_SERVICE);
        if (lm == null) {
            return "";
        }
        String provider = chooseProvider(lm, accuracy);
        try {
            Location cached = bestLastKnown(lm, provider);
            long now = System.currentTimeMillis();
            if (cached != null && Math.abs(now - cached.getTime()) <= FRESH_CACHE_MS) {
                return toJson(cached);
            }

            long waitMs = Math.max(500L, Math.min(60_000L, (long) (timeoutSeconds * 1000.0)));
            final CountDownLatch latch = new CountDownLatch(1);
            final AtomicReference<Location> fresh = new AtomicReference<>(null);

            if (provider != null && lm.isProviderEnabled(provider)) {
                if (Build.VERSION.SDK_INT >= 30) {
                    CancellationSignal signal = new CancellationSignal();
                    try {
                        lm.getCurrentLocation(
                            provider,
                            signal,
                            ctx.getMainExecutor(),
                            new Consumer<Location>() {
                                @Override
                                public void accept(Location location) {
                                    fresh.set(location);
                                    latch.countDown();
                                }
                            }
                        );
                        if (!latch.await(waitMs, TimeUnit.MILLISECONDS)) {
                            signal.cancel();
                        }
                    } catch (InterruptedException err) {
                        signal.cancel();
                        Thread.currentThread().interrupt();
                    }
                } else {
                    LocationListener single = new LocationListener() {
                        @Override
                        public void onLocationChanged(Location location) {
                            fresh.set(location);
                            latch.countDown();
                        }

                        @Override
                        public void onStatusChanged(String p, int status, Bundle extras) {}

                        @Override
                        public void onProviderEnabled(String p) {}

                        @Override
                        public void onProviderDisabled(String p) {}
                    };
                    try {
                        lm.requestSingleUpdate(provider, single, Looper.getMainLooper());
                        latch.await(waitMs, TimeUnit.MILLISECONDS);
                    } catch (InterruptedException err) {
                        Thread.currentThread().interrupt();
                    } finally {
                        lm.removeUpdates(single);
                    }
                }
            }

            Location chosen = fresh.get() != null ? fresh.get() : cached;
            return chosen == null ? "" : toJson(chosen);
        } catch (SecurityException ignored) {
            return "";
        }
    }

    public static synchronized boolean startUpdates(
        String accuracy,
        int minIntervalMs,
        double minDistanceMeters
    ) {
        Context ctx = resolveContext();
        if (ctx == null) {
            return false;
        }
        LocationManager lm = (LocationManager) ctx.getSystemService(Context.LOCATION_SERVICE);
        if (lm == null) {
            return false;
        }
        stopUpdates();
        appContext = ctx;
        String provider = chooseProvider(lm, accuracy);
        if (provider == null) {
            return false;
        }
        activeListener = new LocationListener() {
            @Override
            public void onLocationChanged(Location location) {
                ServiceBridge.dispatchEvent("", "location", toJson(location));
            }

            @Override
            public void onStatusChanged(String p, int status, Bundle extras) {}

            @Override
            public void onProviderEnabled(String p) {}

            @Override
            public void onProviderDisabled(String p) {}
        };
        try {
            lm.requestLocationUpdates(
                provider,
                Math.max(0, minIntervalMs),
                (float) Math.max(0.0, minDistanceMeters),
                activeListener,
                Looper.getMainLooper()
            );
            return true;
        } catch (SecurityException | IllegalArgumentException ignored) {
            activeListener = null;
            return false;
        }
    }

    public static synchronized boolean stopUpdates() {
        if (activeListener == null) {
            return false;
        }
        Context ctx = appContext;
        if (ctx == null) {
            Activity activity = ServiceBridge.currentActivity();
            if (activity != null) {
                ctx = activity.getApplicationContext();
            }
        }
        if (ctx != null) {
            LocationManager lm = (LocationManager) ctx.getSystemService(Context.LOCATION_SERVICE);
            if (lm != null) {
                lm.removeUpdates(activeListener);
            }
        }
        activeListener = null;
        return true;
    }

    private static String chooseProvider(LocationManager lm, String accuracy) {
        String primary = "high".equals(accuracy)
            ? LocationManager.GPS_PROVIDER
            : LocationManager.NETWORK_PROVIDER;
        String secondary = LocationManager.GPS_PROVIDER.equals(primary)
            ? LocationManager.NETWORK_PROVIDER
            : LocationManager.GPS_PROVIDER;
        if (isProviderSafe(lm, primary)) {
            return primary;
        }
        if (isProviderSafe(lm, secondary)) {
            return secondary;
        }
        if (isProviderSafe(lm, LocationManager.PASSIVE_PROVIDER)) {
            return LocationManager.PASSIVE_PROVIDER;
        }
        return primary;
    }

    private static boolean isProviderSafe(LocationManager lm, String provider) {
        try {
            return lm.getAllProviders().contains(provider) && lm.isProviderEnabled(provider);
        } catch (Throwable ignored) {
            return false;
        }
    }

    private static Location bestLastKnown(LocationManager lm, String preferred) {
        Location best = null;
        String[] candidates = {
            preferred,
            LocationManager.GPS_PROVIDER,
            LocationManager.NETWORK_PROVIDER,
            LocationManager.PASSIVE_PROVIDER,
        };
        for (String p : candidates) {
            if (p == null) {
                continue;
            }
            try {
                Location loc = lm.getLastKnownLocation(p);
                if (loc != null && (best == null || loc.getTime() > best.getTime())) {
                    best = loc;
                }
            } catch (SecurityException | IllegalArgumentException ignored) {
            }
        }
        return best;
    }

    private static String toJson(Location loc) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("latitude", loc.getLatitude());
            obj.put("longitude", loc.getLongitude());
            if (loc.hasAltitude()) {
                obj.put("altitude", loc.getAltitude());
            }
            if (loc.hasAccuracy()) {
                obj.put("accuracy_m", (double) loc.getAccuracy());
            }
            if (loc.hasSpeed()) {
                obj.put("speed_mps", (double) loc.getSpeed());
            }
            if (loc.hasBearing()) {
                obj.put("bearing", (double) loc.getBearing());
            }
            obj.put("timestamp", loc.getTime() / 1000.0);
            obj.put("provider", loc.getProvider() == null ? "" : loc.getProvider());
            return obj.toString();
        } catch (Throwable ignored) {
            return "";
        }
    }
}
