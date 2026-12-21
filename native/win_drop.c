/*
 * Explorer transfers ownership of an HDROP with WM_DROPFILES. Hold each handle
 * until the Tk thread polls it. This window procedure never enters Python or Tcl.
 * All exported functions must be called on the thread that owns the window.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <commctrl.h>
#include <shellapi.h>

typedef struct DropNode {
    HDROP files;
    struct DropNode *next;
} DropNode;

typedef struct {
    HWND window;
    DropNode *head;
    DropNode *tail;
    BOOL closing;
} DropQueue;

__declspec(dllexport) HDROP WINAPI DropTake(DropQueue *queue)
{
    DropNode *head = queue->head;
    HDROP files;
    if (!head)
        return NULL;
    files = head->files;
    queue->head = head->next;
    if (!queue->head)
        queue->tail = NULL;
    HeapFree(GetProcessHeap(), 0, head);
    return files;
}

static void discard_drops(DropQueue *queue)
{
    HDROP files;
    while ((files = DropTake(queue)) != NULL)
        DragFinish(files);
}

static LRESULT CALLBACK drop_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp,
                                  UINT_PTR id, DWORD_PTR data)
{
    DropQueue *queue = (DropQueue *)data;
    if (msg == WM_DROPFILES) {
        DropNode *node = queue->closing ? NULL :
            HeapAlloc(GetProcessHeap(), 0, sizeof(*node));
        if (!node) {
            DragFinish((HDROP)wp);
            return 0;
        }
        node->files = (HDROP)wp;
        node->next = NULL;
        if (queue->tail)
            queue->tail->next = node;
        else
            queue->head = node;
        queue->tail = node;
        return 0;
    }
    if (msg == WM_NCDESTROY) {
        RemoveWindowSubclass(hwnd, drop_proc, id);
        queue->window = NULL;
        discard_drops(queue);
        if (queue->closing)
            HeapFree(GetProcessHeap(), 0, queue);
    }
    return DefSubclassProc(hwnd, msg, wp, lp);
}

__declspec(dllexport) DropQueue *WINAPI DropOpen(HWND window)
{
    DropQueue *queue;
    if (GetWindowThreadProcessId(window, NULL) != GetCurrentThreadId()) {
        SetLastError(ERROR_INVALID_WINDOW_HANDLE);
        return NULL;
    }
    queue = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, sizeof(*queue));
    if (!queue) {
        SetLastError(ERROR_NOT_ENOUGH_MEMORY);
        return NULL;
    }
    if (!SetWindowSubclass(window, drop_proc, (UINT_PTR)queue, (DWORD_PTR)queue)) {
        HeapFree(GetProcessHeap(), 0, queue);
        SetLastError(ERROR_INVALID_WINDOW_HANDLE);
        return NULL;
    }
    queue->window = window;
    DragAcceptFiles(window, TRUE);
    return queue;
}

__declspec(dllexport) void WINAPI DropClose(DropQueue *queue)
{
    discard_drops(queue);
    if (queue->window) {
        HWND window = queue->window;
        if (!RemoveWindowSubclass(window, drop_proc, (UINT_PTR)queue)) {
            queue->closing = TRUE;
            DragAcceptFiles(window, FALSE);
            return; /* A still-installed procedure frees its state at WM_NCDESTROY. */
        }
        DragAcceptFiles(window, FALSE);
    }
    HeapFree(GetProcessHeap(), 0, queue);
}
/* SPDX-License-Identifier: MPL-2.0 */
