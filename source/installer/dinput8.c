/* Burd's BF42AI Overhaul - dinput8.dll loader proxy (v2, 2026-11-20).
   BF1942.exe imports only DirectInput8Create from DINPUT8.dll (verified, ARCHITECTURE.md section 1).
   On the game's first call it loads <game>\BF42AI\BF42AI.dll, then forwards to:
     <game>\dinput8_original.dll  (another mod's dinput8 proxy that the installer moved aside), if present,
     else the real %SystemDir%\dinput8.dll.
   Installed / removed by Burds_BF42AI_Overhaul.exe. The g_marker string identifies this file as ours. */
typedef unsigned int u32; typedef void *HANDLE;
#define WINAPI __stdcall
#define IMP __declspec(dllimport)
IMP HANDLE WINAPI LoadLibraryA(const char*); IMP void* WINAPI GetProcAddress(HANDLE,const char*);
IMP u32 WINAPI GetSystemDirectoryA(char*,u32); IMP u32 WINAPI GetModuleFileNameA(void*,char*,u32);
IMP u32 WINAPI GetFileAttributesA(const char*);
typedef long (WINAPI *Create_t)(void*,u32,const void*,void**,void*);
__attribute__((used)) const char g_marker[]="BURDS_BF42AI_OVERHAUL_PROXY v2";
static Create_t g_real; static int g_loaded;
__attribute__((noinline)) static void cat(char *d,u32 *n,const char *s){ while(*s && *n<290) d[(*n)++]=*s++; d[*n]=0; }
static u32 gameDir(char *p){ u32 n=GetModuleFileNameA(0,p,260); while(n && p[n-1]!='\\') n--; p[n]=0; return n; }
long WINAPI DirectInput8Create(void *hinst,u32 ver,const void *iid,void **out,void *outer){
  if(!g_loaded){ g_loaded=1; char p[300]; u32 n=gameDir(p); cat(p,&n,"BF42AI\\BF42AI.dll");
    if(GetFileAttributesA(p)!=0xFFFFFFFFu) LoadLibraryA(p); }
  if(!g_real){ char p[300]; u32 n=gameDir(p); cat(p,&n,"dinput8_original.dll"); HANDLE h=0;
    if(GetFileAttributesA(p)!=0xFFFFFFFFu) h=LoadLibraryA(p);
    if(!h){ n=GetSystemDirectoryA(p,260); cat(p,&n,"\\dinput8.dll"); h=LoadLibraryA(p); }
    if(h) g_real=(Create_t)GetProcAddress(h,"DirectInput8Create"); }
  return g_real ? g_real(hinst,ver,iid,out,outer) : (long)0x80004005; /* E_FAIL */
}
int WINAPI _DllMainCRTStartup(void *h,u32 r,void *x){ (void)h;(void)r;(void)x; return 1; }
