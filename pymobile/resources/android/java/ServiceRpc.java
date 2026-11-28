package org.pymobile.app;

import android.app.Activity;
import android.content.Context;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import org.json.JSONArray;
import org.json.JSONObject;

/** Dispatches ``__service_call__`` JSON RPCs from Python to Java service/plugin classes. */
final class ServiceRpc {
    static final String PREFIX = "{\"__service_call__\":";

    private ServiceRpc() {}

    static void handle(final String json) {
        new Thread(new Runnable() {
            @Override
            public void run() {
                String callId = "";
                JSONObject reply = new JSONObject();
                try {
                    JSONObject root = new JSONObject(json);
                    JSONObject call = root.getJSONObject("__service_call__");
                    callId = call.optString("id", "");
                    String className = call.getString("class");
                    String methodName = call.getString("method");
                    JSONArray argsJson = call.optJSONArray("args");
                    int argc = argsJson == null ? 0 : argsJson.length();

                    Class<?> clazz = Class.forName(className);
                    MainActivity activity = MainActivity.current();
                    Object result = invokeStatic(clazz, methodName, argsJson, argc, activity);
                    reply.put("ok", true);
                    reply.put("value", result == null ? JSONObject.NULL : result);
                } catch (Throwable err) {
                    Throwable cause = err instanceof InvocationTargetException && err.getCause() != null
                            ? err.getCause()
                            : err;
                    try {
                        reply.put("ok", false);
                        reply.put("error", cause.getClass().getSimpleName() + ": " + cause.getMessage());
                    } catch (Throwable ignored) {
                    }
                }
                Native.dispatchEvent(callId, "__service_result__", reply.toString());
            }
        }, "pymobile-service-rpc").start();
    }

    private static Object invokeStatic(
            Class<?> clazz, String methodName, JSONArray argsJson, int argc, Context ctx)
            throws Exception {
        Method[] methods = clazz.getMethods();
        for (int pass = 0; pass < 2; pass++) {
            boolean injectContext = (pass == 1);
            int expectedParams = injectContext ? argc + 1 : argc;
            for (Method candidate : methods) {
                if (!Modifier.isStatic(candidate.getModifiers())
                        || !candidate.getName().equals(methodName)) {
                    continue;
                }
                Class<?>[] paramTypes = candidate.getParameterTypes();
                if (paramTypes.length != expectedParams) {
                    continue;
                }
                if (injectContext && (paramTypes.length == 0
                        || (!paramTypes[0].isAssignableFrom(Activity.class)
                        && paramTypes[0] != Context.class))) {
                    continue;
                }
                Object[] invokeArgs = new Object[expectedParams];
                boolean ok = true;
                int offset = injectContext ? 1 : 0;
                if (injectContext) {
                    invokeArgs[0] = ctx;
                }
                for (int i = 0; i < argc; i++) {
                    Object raw = argsJson.isNull(i) ? null : argsJson.get(i);
                    try {
                        invokeArgs[i + offset] = coerceArg(paramTypes[i + offset], raw);
                    } catch (IllegalArgumentException bad) {
                        ok = false;
                        break;
                    }
                }
                if (!ok) {
                    continue;
                }
                return candidate.invoke(null, invokeArgs);
            }
        }
        throw new NoSuchMethodException(clazz.getName() + "." + methodName + "(" + argc + " args)");
    }

    private static Object coerceArg(Class<?> target, Object raw) {
        if (target == String.class) {
            return raw == null ? "" : String.valueOf(raw);
        }
        if (target == int.class || target == Integer.class) {
            if (raw instanceof Number) return ((Number) raw).intValue();
            if (raw instanceof String) return Integer.parseInt((String) raw);
            throw new IllegalArgumentException("expected int");
        }
        if (target == long.class || target == Long.class) {
            if (raw instanceof Number) return ((Number) raw).longValue();
            if (raw instanceof String) return Long.parseLong((String) raw);
            throw new IllegalArgumentException("expected long");
        }
        if (target == double.class || target == Double.class) {
            if (raw instanceof Number) return ((Number) raw).doubleValue();
            if (raw instanceof String) return Double.parseDouble((String) raw);
            throw new IllegalArgumentException("expected double");
        }
        if (target == float.class || target == Float.class) {
            if (raw instanceof Number) return ((Number) raw).floatValue();
            if (raw instanceof String) return Float.parseFloat((String) raw);
            throw new IllegalArgumentException("expected float");
        }
        if (target == boolean.class || target == Boolean.class) {
            if (raw instanceof Boolean) return raw;
            if (raw instanceof String) return Boolean.parseBoolean((String) raw);
            throw new IllegalArgumentException("expected boolean");
        }
        if (target == String[].class && raw instanceof JSONArray) {
            JSONArray arr = (JSONArray) raw;
            String[] out = new String[arr.length()];
            for (int i = 0; i < arr.length(); i++) {
                out[i] = arr.optString(i, "");
            }
            return out;
        }
        if (raw == null || target.isInstance(raw)) {
            return raw;
        }
        throw new IllegalArgumentException("incompatible arg for " + target.getName());
    }
}
