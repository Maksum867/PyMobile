/* Experimental PyMobile iOS: the C side of the CPython host.
 *
 * The Swift app never embeds Python directly: it talks to this small C API,
 * which owns the interpreter, the thread it runs on, and the queue between
 * SwiftUI and the Python event loop. Keeping `Python.h` out of Swift keeps the
 * Swift build working when CPython is not linked in (the default on a plain
 * checkout), and gives one place to change when PEP 730's layout moves.
 *
 * Compiled in one of two modes:
 *   PYMOBILE_HAVE_CPYTHON defined    — real embedding (the default when the
 *                                      iOS arm64 Python.xcframework is linked);
 *   PYMOBILE_HAVE_CPYTHON not defined — stubs that report "not available", so
 *                                      `swift build` and CI still succeed.
 */

#ifndef PYMOBILE_IOS_H
#define PYMOBILE_IOS_H

#ifdef __cplusplus
extern "C" {
#endif

/* Called on the Python thread with the JSON tree the renderer should draw. */
typedef void (*pymobile_ios_tree_callback)(const char *json);

/* Called once with a human-readable message when startup fails. */
typedef void (*pymobile_ios_error_callback)(const char *message);

/* Register the sink for rendered trees. Call before pymobile_ios_start. */
void pymobile_ios_set_tree_callback(pymobile_ios_tree_callback callback);

/* Register the sink for fatal startup errors. */
void pymobile_ios_set_error_callback(pymobile_ios_error_callback callback);

/* Start CPython on a background thread and run `entry` inside `app_dir`.
 * Returns 0 when the thread started; a non-zero code otherwise, with the
 * reason in `error` (free it with pymobile_ios_free_string). */
int pymobile_ios_start(const char *home,
                       const char *app_dir,
                       const char *entry,
                       char **error);

/* Ask the interpreter to stop and join its thread. Safe to call twice. */
void pymobile_ios_stop(void);

/* Queue one UI event for the Python event loop. Called from the main thread. */
int pymobile_ios_push_event(const char *widget_id, const char *kind, const char *value);

/* Wait up to `timeout_ms` (-1 = forever) for the next UI event.
 * Returns 1 and fills the three out-parameters when one arrived, 0 on timeout,
 * -1 when the interpreter is not running. Free the strings with
 * pymobile_ios_free_string. Only the Python event loop thread calls this. */
int pymobile_ios_pop_event(int timeout_ms, char **widget_id, char **kind, char **value);

/* Whether an interpreter is currently running. */
int pymobile_ios_is_running(void);

/* Release a string returned through this API. */
void pymobile_ios_free_string(char *text);

#ifdef __cplusplus
}
#endif

#endif /* PYMOBILE_IOS_H */
