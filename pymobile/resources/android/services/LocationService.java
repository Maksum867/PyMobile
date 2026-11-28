package org.pymobile.app.services;

import android.app.Activity;
import android.content.Context;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.os.Bundle;
import android.os.Looper;
import org.json.JSONObject;

/**
 * Android LocationManager integration for single fixes and continuous updates.
 */
public final class LocationService {
    private static LocationListener activeListener;

    private LocationService() {}

    public static boolean isEnabled() {
        Activity activity = ServiceBridge.currentActivity();
        if (activity == null) {
            return false;
        }
        LocationManager lm = (LocationManager) activity.getSystemService(Context.LOCATION_SERVICE);
        if (lm == null) {
            return false;
        }
        return lm.isProviderEnabled(LocationManager.GPS_PROVIDER)
            || lm.isProviderEnabled(LocationManager.NETWORK_PROVIDER);
    }

    public static String getCurrent(String accuracy, double timeoutSeconds) {
        Activity activity = ServiceBridge.currentActivity();
        if (activity == null) {
            return "";
        }
        LocationManager lm = (LocationManager) activity.getSystemService(Context.LOCATION_SERVICE);
        if (lm == null) {
            return "";
        }
        String provider = "high".equals(accuracy)
            ? LocationManager.GPS_PROVIDER
            : LocationManager.NETWORK_PROVIDER;
        try {
            Location loc = lm.getLastKnownLocation(provider);
            if (loc == null && LocationManager.GPS_PROVIDER.equals(provider)) {
                loc = lm.getLastKnownLocation(LocationManager.NETWORK_PROVIDER);
            }
            return loc == null ? "" : toJson(loc);
        } catch (SecurityException ignored) {
            return "";
        }
    }

    public static synchronized boolean startUpdates(
        String accuracy,
        int minIntervalMs,
        double minDistanceMeters
    ) {
        Activity activity = ServiceBridge.currentActivity();
        if (activity == null) {
            return false;
        }
        LocationManager lm = (LocationManager) activity.getSystemService(Context.LOCATION_SERVICE);
        if (lm == null) {
            return false;
        }
        stopUpdates();
        String provider = "high".equals(accuracy)
            ? LocationManager.GPS_PROVIDER
            : LocationManager.NETWORK_PROVIDER;
        activeListener = new LocationListener() {
            @Override
            public void onLocationChanged(Location location) {
                ServiceBridge.dispatchEvent("", "location", toJson(location));
            }

            @Override
            public void onStatusChanged(String provider, int status, Bundle extras) {}

            @Override
            public void onProviderEnabled(String provider) {}

            @Override
            public void onProviderDisabled(String provider) {}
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
        } catch (SecurityException ignored) {
            activeListener = null;
            return false;
        }
    }

    public static synchronized boolean stopUpdates() {
        if (activeListener == null) {
            return false;
        }
        Activity activity = ServiceBridge.currentActivity();
        if (activity != null) {
            LocationManager lm = (LocationManager) activity.getSystemService(Context.LOCATION_SERVICE);
            if (lm != null) {
                lm.removeUpdates(activeListener);
            }
        }
        activeListener = null;
        return true;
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
