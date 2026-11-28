package org.pymobile.app.services;

import android.content.Context;

public final class IapService {
    private IapService() {}

    public static boolean isAvailable(Context ctx) {
        try {
            Class.forName("com.android.billingclient.api.BillingClient");
            return true;
        } catch (Throwable ignored) {
            return false;
        }
    }

    public static String queryProducts(Context ctx, String productIdsJson, String productType) {
        return "[]";
    }

    public static String purchase(Context ctx, String productId, String productType) {
        return "";
    }

    public static boolean acknowledge(Context ctx, String purchaseToken) {
        return false;
    }

    public static boolean consume(Context ctx, String purchaseToken) {
        return false;
    }

    public static String restorePurchases(Context ctx) {
        return "[]";
    }
}
