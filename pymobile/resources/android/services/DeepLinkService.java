package org.pymobile.app.services;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;

public final class DeepLinkService {
    private DeepLinkService() {}

    public static String initialLink(Context ctx) {
        if (ctx instanceof Activity) {
            Intent intent = ((Activity) ctx).getIntent();
            if (intent != null) {
                Uri data = intent.getData();
                if (data != null) return data.toString();
            }
        }
        return "";
    }
}
