package org.pymobile.app.services;

import android.content.Context;
import android.content.Intent;
import android.location.Address;
import android.location.Geocoder;
import android.net.Uri;
import java.util.List;
import java.util.Locale;
import org.json.JSONObject;

public final class MapsService {
    private MapsService() {}

    public static boolean openLocation(Context ctx, double lat, double lng, String label, int zoom) {
        try {
            String q = label != null && !label.isEmpty()
                    ? Uri.encode(lat + "," + lng + "(" + label + ")")
                    : (lat + "," + lng);
            Uri uri = Uri.parse("geo:" + lat + "," + lng + "?q=" + q + "&z=" + zoom);
            Intent intent = new Intent(Intent.ACTION_VIEW, uri);
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            ctx.startActivity(intent);
            return true;
        } catch (Throwable ignored) {
            return false;
        }
    }

    public static boolean openDirections(
            Context ctx, double destLat, double destLng, String originLat, String originLng, String mode) {
        try {
            Uri uri = Uri.parse("google.navigation:q=" + destLat + "," + destLng);
            Intent intent = new Intent(Intent.ACTION_VIEW, uri);
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            ctx.startActivity(intent);
            return true;
        } catch (Throwable ignored) {
            return false;
        }
    }

    public static String geocode(Context ctx, String address) {
        try {
            Geocoder geocoder = new Geocoder(ctx, Locale.getDefault());
            List<Address> matches = geocoder.getFromLocationName(address, 1);
            if (matches == null || matches.isEmpty()) return "";
            Address first = matches.get(0);
            JSONObject obj = new JSONObject();
            obj.put("latitude", first.getLatitude());
            obj.put("longitude", first.getLongitude());
            return obj.toString();
        } catch (Throwable ignored) {
            return "";
        }
    }

    public static String reverseGeocode(Context ctx, double lat, double lng) {
        try {
            Geocoder geocoder = new Geocoder(ctx, Locale.getDefault());
            List<Address> matches = geocoder.getFromLocation(lat, lng, 1);
            if (matches == null || matches.isEmpty()) return "";
            return matches.get(0).getAddressLine(0);
        } catch (Throwable ignored) {
            return "";
        }
    }
}
