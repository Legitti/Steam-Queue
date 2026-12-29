#include <windows.h>

#include <dwmapi.h>

/* Retain WS_THICKFRAME for native hit testing but paint its nonclient
   area black. Never paint over the Tk client or its children. */
static void paint_frame(HWND window) {
    RECT bounds, client;
    if (!GetWindowRect(window,&bounds) || !GetClientRect(window,&client)) return;
    MapWindowPoints(window,NULL,(POINT *)&client,2);
    OffsetRect(&client,-bounds.left,-bounds.top);
    OffsetRect(&bounds,-bounds.left,-bounds.top);
    HDC dc=GetWindowDC(window);
    if (!dc) return;
    ExcludeClipRect(dc,client.left,client.top,client.right,client.bottom);
    FillRect(dc,&bounds,(HBRUSH)GetStockObject(BLACK_BRUSH));
    ReleaseDC(window,dc);
}
static void corners(HWND window,int radius) {
    if (!radius || IsIconic(window)) return;
    if (IsZoomed(window)) { SetWindowRgn(window,NULL,TRUE); return; }
    RECT r;
    if (!GetWindowRect(window,&r)) return;
    HRGN region=CreateRoundRectRgn(0,0,r.right-r.left+1,r.bottom-r.top+1,2*radius,2*radius);
    if (region && !SetWindowRgn(window,region,TRUE)) DeleteObject(region);
}
/* Use USER32 directly. Some Windows COMCTL32 versions do not export
   the subclass helpers by name. Each Tk wrapper owns its own procedure. */
typedef struct { WNDPROC previous; int radius; BOOL sizing; } Frame;
static const WCHAR key[]=L"Legitti.SteamQueue.Frame";
static LRESULT CALLBACK frame_proc(HWND w,UINT msg,WPARAM wp,LPARAM lp) {
    Frame *frame=(Frame *)GetPropW(w,key);
    if (!frame) return DefWindowProcW(w,msg,wp,lp);
    WNDPROC previous=frame->previous;
    switch (msg) {
    case WM_NCPAINT: paint_frame(w); return 0;
    case WM_NCACTIVATE: {
        LRESULT result=CallWindowProcW(previous,w,msg,wp,-1);
        if (IsWindow(w)) paint_frame(w);
        return result;
    }
    case WM_SIZING:
        // A region built for the old size clips newly exposed pixels.
        // On legacy Windows remove it once and restore it after the drag.
        if (!frame->sizing) {
            frame->sizing=TRUE;
            if (frame->radius) SetWindowRgn(w,NULL,FALSE);
        }
        break;
    case WM_WINDOWPOSCHANGED: {
        // Tk may consume WM_WINDOWPOSCHANGED without generating WM_SIZE.
        // Match the installed region to the final native bounds after layout.
        BOOL resized=!(((WINDOWPOS *)lp)->flags & SWP_NOSIZE);
        int radius=frame->radius;
        BOOL refresh=resized && radius && !frame->sizing;
        LRESULT result=CallWindowProcW(previous,w,msg,wp,lp);
        if (refresh && IsWindow(w)) corners(w,radius);
        return result;
    }
    case WM_EXITSIZEMOVE:
        if (frame->sizing) {
            frame->sizing=FALSE;
            int radius=frame->radius;
            LRESULT result=CallWindowProcW(previous,w,msg,wp,lp);
            if (IsWindow(w)) {
                corners(w,radius);
                RedrawWindow(w,NULL,NULL,RDW_INVALIDATE|RDW_FRAME|RDW_ALLCHILDREN);
            }
            return result;
        }
        break;
    case WM_NCDESTROY:
        SetWindowLongPtrW(w,GWLP_WNDPROC,(LONG_PTR)previous);
        RemovePropW(w,key);
        HeapFree(GetProcessHeap(),0,frame);
        break;
    }
    return CallWindowProcW(previous,w,msg,wp,lp);
}
__declspec(dllexport) BOOL WINAPI StyleFrame(HWND w,int radius) {
    if (GetWindowThreadProcessId(w,NULL)!=GetCurrentThreadId()) return FALSE;
    if (GetPropW(w,key)) return TRUE;
    DWORD round=2,none=0xfffffffe;
    if (radius==0 && FAILED(DwmSetWindowAttribute(w,33,&round,sizeof(round)))) radius=10;
    DwmSetWindowAttribute(w,34,&none,sizeof(none));
    Frame *frame=HeapAlloc(GetProcessHeap(),HEAP_ZERO_MEMORY,sizeof(Frame));
    if (!frame) return FALSE;
    frame->radius=radius;
    if (!SetPropW(w,key,(HANDLE)frame)) {
        HeapFree(GetProcessHeap(),0,frame);
        return FALSE;
    }
    frame->previous=(WNDPROC)SetWindowLongPtrW(w,GWLP_WNDPROC,(LONG_PTR)frame_proc);
    if (!frame->previous) {
        RemovePropW(w,key);
        HeapFree(GetProcessHeap(),0,frame);
        return FALSE;
    }
    corners(w,radius);
    paint_frame(w);
    return TRUE;
}
