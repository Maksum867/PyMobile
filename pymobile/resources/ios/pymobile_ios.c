/* Experimental PyMobile iOS: CPython host for the SwiftUI app.
 *
 * Responsibilities, in the order they matter:
 *
 *  1. start CPython once, on a thread of its own, from the interpreters
 *     directory that ships inside the app bundle;
 *  2. run the app's entry point with `sys.path` pointing at the bundled
 *     sources, so `import pymobile` finds the framework next to the app;
 *  3. carry UI events from SwiftUI (main thread) to the Python event loop
 *     (Python thread) through one mutex-protected queue — the iOS twin of what
 *     `pymobile_jni.c` does for Android, without JNI.
 *
 * The tree the framework renders is handed back through a C callback, so no
 * Swift type has to be known here.
 *
 * Without PYMOBILE_HAVE_CPYTHON every entry point is a stub that reports
 * "not available": the package still builds and tests on a machine that has no
 * iOS Python.xcframework, and a build that links CPython gets the real code.
 */

/* pthread_cond_timedwait and clock_gettime are POSIX: ask for them explicitly
 * so a strict -std=c11 build (glibc, not just Apple's clang) sees the
 * declarations. Must precede every system header. */
#define _POSIX_C_SOURCE 200809L

#include "pymobile_ios.h"

#include <pthread.h>
#include <time.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ------------------------------------------------------------------ queue */

typedef struct {
    char *widget_id;
    char *kind;
    char *value;
} ios_event;

static pthread_mutex_t q_mutex = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t q_cond = PTHREAD_COND_INITIALIZER;
static ios_event *q_events = NULL;
static size_t q_count = 0;
static size_t q_capacity = 0;
static int q_stopped = 0;

static pymobile_ios_tree_callback g_tree_callback = NULL;
static pymobile_ios_error_callback g_error_callback = NULL;

void pymobile_ios_set_tree_callback(pymobile_ios_tree_callback callback) {
    g_tree_callback = callback;
}

void pymobile_ios_set_error_callback(pymobile_ios_error_callback callback) {
    g_error_callback = callback;
}

void pymobile_ios_free_string(char *text) {
    free(text);
}

/* strdup is POSIX; spelling it out keeps the file warning-free on strict
 * toolchains and lets the stub build the same code path. */
static char *pm_strdup(const char *text) {
    size_t length;
    char *copy;
    if (!text) {
        text = "";
    }
    length = strlen(text);
    copy = (char *)malloc(length + 1);
    if (!copy) {
        return NULL;
    }
    memcpy(copy, text, length + 1);
    return copy;
}

static void free_event(ios_event *event) {
    free(event->widget_id);
    free(event->kind);
    free(event->value);
    event->widget_id = NULL;
    event->kind = NULL;
    event->value = NULL;
}

int pymobile_ios_push_event(const char *widget_id, const char *kind, const char *value) {
    ios_event *grown;
    int signal = 0;

    /* Lifecycle events carry no widget: a NULL id is "", not an error. */
    pthread_mutex_lock(&q_mutex);
    if (q_stopped) {
        pthread_mutex_unlock(&q_mutex);
        return -1;
    }
    if (q_count == q_capacity) {
        size_t next = q_capacity ? q_capacity * 2 : 32;
        grown = (ios_event *)realloc(q_events, next * sizeof(ios_event));
        if (!grown) {
            pthread_mutex_unlock(&q_mutex);
            return -2;
        }
        q_events = grown;
        q_capacity = next;
    }
    q_events[q_count].widget_id = pm_strdup(widget_id);
    q_events[q_count].kind = pm_strdup(kind);
    q_events[q_count].value = pm_strdup(value);
    if (!q_events[q_count].widget_id || !q_events[q_count].kind || !q_events[q_count].value) {
        free_event(&q_events[q_count]);
        pthread_mutex_unlock(&q_mutex);
        return -2;
    }
    q_count += 1;
    signal = 1;
    pthread_mutex_unlock(&q_mutex);

    if (signal) {
        pthread_cond_signal(&q_cond);
    }
    return 0;
}

int pymobile_ios_pop_event(int timeout_ms, char **widget_id, char **kind, char **value) {
    int rc = 1;

    if (widget_id) {
        *widget_id = NULL;
    }
    if (kind) {
        *kind = NULL;
    }
    if (value) {
        *value = NULL;
    }

    pthread_mutex_lock(&q_mutex);
    while (q_count == 0 && !q_stopped) {
        if (timeout_ms < 0) {
            rc = pthread_cond_wait(&q_cond, &q_mutex);
        } else {
            struct timespec deadline;
            clock_gettime(CLOCK_REALTIME, &deadline);
            deadline.tv_sec += timeout_ms / 1000;
            deadline.tv_nsec += (long)(timeout_ms % 1000) * 1000000L;
            if (deadline.tv_nsec >= 1000000000L) {
                deadline.tv_sec += 1;
                deadline.tv_nsec -= 1000000000L;
            }
            rc = pthread_cond_timedwait(&q_cond, &q_mutex, &deadline);
        }
        if (rc != 0) {
            /* ETIMEDOUT (and spurious EINTR) end the wait: the caller decides
             * whether to block again, exactly like next_event(-1) on Android. */
            break;
        }
    }
    if (q_count == 0) {
        int stopped = q_stopped;
        pthread_mutex_unlock(&q_mutex);
        return stopped ? -1 : 0;
    }
    if (widget_id) {
        *widget_id = q_events[0].widget_id;
    }
    if (kind) {
        *kind = q_events[0].kind;
    }
    if (value) {
        *value = q_events[0].value;
    }
    q_events[0].widget_id = NULL;
    q_events[0].kind = NULL;
    q_events[0].value = NULL;
    memmove(q_events, q_events + 1, (q_count - 1) * sizeof(ios_event));
    q_count -= 1;
    pthread_mutex_unlock(&q_mutex);
    return 1;
}

/* ------------------------------------------------------- without CPython */

#ifndef PYMOBILE_HAVE_CPYTHON

int pymobile_ios_start(const char *home, const char *app_dir, const char *entry, char **error) {
    (void)home;
    (void)app_dir;
    (void)entry;
    if (error) {
        *error = pm_strdup(
            "this build has no CPython: configure the iOS target with "
            "PYMOBILE_HAVE_CPYTHON and link Python.xcframework");
    }
    return 2;
}

void pymobile_ios_stop(void) {
}

int pymobile_ios_is_running(void) {
    return 0;
}

/* ---------------------------------------------------------- with CPython */

#else /* PYMOBILE_HAVE_CPYTHON */

#include <Python.h>

static pthread_t g_thread;
static int g_thread_started = 0;
static int g_running = 0;
static char *g_home = NULL;
static char *g_app_dir = NULL;
static char *g_entry = NULL;

/* The bootstrap runs with injected values, never with source built from them:
 * a path containing a quote used to break the generated code. */
static const char *k_bootstrap =
    "import os, sys\n"
    "sys.path.insert(0, _PYMOBILE_APP)\n"
    "os.chdir(_PYMOBILE_APP)\n"
    "os.environ['PYMOBILE_IOS_BUNDLE'] = _PYMOBILE_BUNDLE\n"
    "os.environ['ANDROID_APP_PATH'] = _PYMOBILE_APP\n"
    "import runpy\n"
    "runpy.run_path(os.path.join(_PYMOBILE_APP, _PYMOBILE_ENTRY), run_name='__main__')\n";

static void report_error(const char *message) {
    if (g_error_callback && message) {
        g_error_callback(message);
    }
}

static void print_and_report(const char *prefix) {
    PyObject *type = NULL, *value = NULL, *traceback = NULL;
    PyErr_Fetch(&type, &value, &traceback);
    PyErr_NormalizeException(&type, &value, &traceback);
    if (value && value != Py_None) {
        PyObject *text = PyObject_Str(value);
        if (text) {
            const char *utf8 = PyUnicode_AsUTF8(text);
            char buffer[1024];
            snprintf(buffer, sizeof(buffer), "%s: %s", prefix, utf8 ? utf8 : "(no message)");
            report_error(buffer);
            Py_DECREF(text);
        }
    } else {
        report_error(prefix);
    }
    PyErr_Display(type, value, traceback);
    Py_XDECREF(type);
    Py_XDECREF(value);
    Py_XDECREF(traceback);
}

/* The framework's C entry point for events: `_pymobile_ios.next_event(ms)`.
 * Python code (IosBridge) calls into this, so the queue has exactly one
 * reader and no Python object crosses threads. */
static PyObject *py_next_event(PyObject *self, PyObject *args) {
    int timeout_ms = -1;
    char *widget_id = NULL;
    char *kind = NULL;
    char *value = NULL;
    int rc;

    (void)self;
    if (!PyArg_ParseTuple(args, "|i", &timeout_ms)) {
        return NULL;
    }
    Py_BEGIN_ALLOW_THREADS
    rc = pymobile_ios_pop_event(timeout_ms, &widget_id, &kind, &value);
    Py_END_ALLOW_THREADS

    if (rc == 1) {
        PyObject *tuple = Py_BuildValue("(sss)", widget_id, kind, value);
        free(widget_id);
        free(kind);
        free(value);
        return tuple;
    }
    if (rc == 0) {
        Py_RETURN_NONE;
    }
    Py_RETURN_NONE;
}

/* `_pymobile_ios.emit_json(payload)` sends a rendered tree to SwiftUI. */
static PyObject *py_emit_json(PyObject *self, PyObject *args) {
    const char *payload = NULL;

    (void)self;
    if (!PyArg_ParseTuple(args, "s", &payload)) {
        return NULL;
    }
    if (g_tree_callback && payload) {
        g_tree_callback(payload);
    }
    Py_RETURN_NONE;
}

/* `_pymobile_ios.push_event(widget_id, kind, value)` queues one event from the
 * Python side. The framework uses it for `__wake__` — a background thread has
 * to reach the event loop, and the queue is the only channel into it. */
static PyObject *py_push_event(PyObject *self, PyObject *args) {
    const char *widget_id = "";
    const char *kind = "";
    const char *value = "";
    int rc;

    (void)self;
    if (!PyArg_ParseTuple(args, "|sss", &widget_id, &kind, &value)) {
        return NULL;
    }
    rc = pymobile_ios_push_event(widget_id, kind, value);
    if (rc < 0) {
        PyErr_SetString(PyExc_MemoryError, "could not queue the event");
        return NULL;
    }
    Py_RETURN_NONE;
}

static PyMethodDef ios_methods[] = {
    {"next_event", py_next_event, METH_VARARGS,
     "Block up to timeout_ms (-1 forever) for the next UI event."},
    {"emit_json", py_emit_json, METH_VARARGS,
     "Hand one rendered widget tree to the SwiftUI renderer."},
    {"push_event", py_push_event, METH_VARARGS,
     "Queue one UI event from Python, for example `__wake__`."},
    {NULL, NULL, 0, NULL},
};

static struct PyModuleDef ios_module = {
    PyModuleDef_HEAD_INIT,
    "_pymobile_ios",
    "Experimental PyMobile iOS host: the event queue and the renderer sink.",
    -1,
    ios_methods,
    NULL,
    NULL,
    NULL,
    NULL,
};

static PyObject *init_ios_module(void) {
    return PyModule_Create(&ios_module);
}

static void *python_thread(void *argument) {
    PyStatus status;
    PyPreConfig preconfig;
    PyConfig config;
    int rc = 1;
    wchar_t *whome = NULL;

    (void)argument;

    PyPreConfig_InitIsolatedConfig(&preconfig);
    preconfig.utf8_mode = 1;
    status = Py_PreInitialize(&preconfig);
    if (PyStatus_Exception(status)) {
        report_error(status.err_msg ? status.err_msg : "Py_PreInitialize failed");
        return NULL;
    }

    PyConfig_InitIsolatedConfig(&config);
    config.write_bytecode = 0;
    /* iOS has no signals for us to own: UIKit runs the process. */
    config.install_signal_handlers = 0;
    config.use_environment = 0;
    config.user_site_directory = 0;

    whome = Py_DecodeLocale(g_home ? g_home : "", NULL);
    if (whome) {
        PyConfig_SetString(&config, &config.home, whome);
    }
    {
        wchar_t *argv[] = {L"pymobile", NULL};
        PyConfig_SetArgv(&config, 1, argv);
    }

    if (PyImport_AppendInittab("_pymobile_ios", init_ios_module) != 0) {
        report_error("could not register _pymobile_ios");
    }

    status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (whome) {
        PyMem_RawFree(whome);
    }
    if (PyStatus_Exception(status)) {
        report_error(status.err_msg ? status.err_msg : "Py_InitializeFromConfig failed");
        return NULL;
    }

    g_running = 1;
    {
        PyObject *main_module = PyImport_AddModule("__main__");
        PyObject *globals = main_module ? PyModule_GetDict(main_module) : NULL;
        PyObject *result = NULL;

        if (!globals) {
            print_and_report("no __main__ module");
        } else {
            PyObject *app = PyUnicode_FromString(g_app_dir ? g_app_dir : "");
            PyObject *bundle = PyUnicode_FromString(g_app_dir ? g_app_dir : "");
            PyObject *entry = PyUnicode_FromString(g_entry ? g_entry : "main.py");
            if (app && bundle && entry) {
                PyDict_SetItemString(globals, "_PYMOBILE_APP", app);
                PyDict_SetItemString(globals, "_PYMOBILE_BUNDLE", bundle);
                PyDict_SetItemString(globals, "_PYMOBILE_ENTRY", entry);
                result = PyRun_String(k_bootstrap, Py_file_input, globals, globals);
            }
            Py_XDECREF(app);
            Py_XDECREF(bundle);
            Py_XDECREF(entry);
            if (!result) {
                if (PyErr_ExceptionMatches(PyExc_SystemExit)) {
                    PyErr_Clear();
                } else {
                    print_and_report("the app raised during startup");
                }
            }
            Py_XDECREF(result);
        }
    }

    /* `App.run()` blocks in the event loop, so this line is reached when the
     * app stopped itself; finalising then keeps a relaunch clean. */
    Py_FinalizeEx();
    g_running = 0;
    rc = 0;
    return (void *)(intptr_t)rc;
}

int pymobile_ios_start(const char *home, const char *app_dir, const char *entry, char **error) {
    if (g_thread_started) {
        return 0;
    }
    if (!app_dir || !*app_dir) {
        if (error) {
            *error = pm_strdup("app_dir is empty: the bundled sources are missing");
        }
        return 1;
    }
    g_home = pm_strdup(home);
    g_app_dir = pm_strdup(app_dir);
    g_entry = pm_strdup(entry ? entry : "main.py");

    pthread_mutex_lock(&q_mutex);
    q_stopped = 0;
    pthread_mutex_unlock(&q_mutex);

    if (pthread_create(&g_thread, NULL, python_thread, NULL) != 0) {
        if (error) {
            *error = pm_strdup("could not create the Python thread");
        }
        return 1;
    }
    g_thread_started = 1;
    return 0;
}

void pymobile_ios_stop(void) {
    pthread_mutex_lock(&q_mutex);
    q_stopped = 1;
    pthread_cond_broadcast(&q_cond);
    pthread_mutex_unlock(&q_mutex);

    if (g_thread_started) {
        /* The interpreter is interrupted through the queue: the event loop's
         * next_event() returns -1 and App.run() unwinds on its own. Joining
         * here would block the main thread for as long as the app's cleanup
         * takes, which UIKit does not allow during a terminate callback. */
        pthread_detach(g_thread);
        g_thread_started = 0;
    }
}

int pymobile_ios_is_running(void) {
    return g_running;
}

#endif /* PYMOBILE_HAVE_CPYTHON */
