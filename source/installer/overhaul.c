/* Burd's BF42AI Overhaul - enable / disable tool (Burds_BF42AI_Overhaul.exe), 2026-11-20.
   Enable : installs the dinput8.dll loader proxy (embedded as resource 101) next to the chosen BF1942.exe, so
            <game>\BF42AI\BF42AI.dll loads every time the game starts. Another mod's dinput8.dll is moved aside to
            dinput8_original.dll and chained by the proxy.
   Disable: removes the proxy and puts any moved-aside dinput8.dll back - the game runs unmodified.
   Inject : loads BF42AI.dll into a BF1942.exe that is already running (CreateRemoteThread + LoadLibraryA).
   Compatibility: the exe's section layout and its bytes at every exe site BF42AI (DLL + brain) uses must match (exesig.h, the same check
   BF42AI.dll runs at start-up) - so modified exes (e.g. 4K-resolution tweaks) that leave those sites alone are accepted.
   Built with clang + lld-link, no C runtime (see build_overhaul.sh). */
typedef unsigned int u32; typedef unsigned short u16; typedef unsigned char u8; typedef int BOOL;
typedef void *HANDLE; typedef void *HWND; typedef long LRESULT; typedef u32 WPARAM; typedef long LPARAM;
#define WINAPI __stdcall
#define IMP __declspec(dllimport)
#define INVALID ((HANDLE)-1)
#define NOFILE 0xFFFFFFFFu

/* ---- kernel32 ---- */
IMP void* WINAPI LoadLibraryA(const char*); IMP void* WINAPI GetProcAddress(HANDLE,const char*);
IMP u32 WINAPI GetModuleFileNameA(void*,char*,u32); IMP HANDLE WINAPI GetModuleHandleA(const char*);
IMP u32 WINAPI GetFileAttributesA(const char*);
IMP HANDLE WINAPI CreateFileA(const char*,u32,u32,void*,u32,u32,HANDLE);
IMP BOOL WINAPI ReadFile(HANDLE,void*,u32,u32*,void*); IMP BOOL WINAPI WriteFile(HANDLE,const void*,u32,u32*,void*);
IMP BOOL WINAPI CloseHandle(HANDLE); IMP BOOL WINAPI DeleteFileA(const char*); IMP BOOL WINAPI MoveFileExA(const char*,const char*,u32);
IMP HANDLE WINAPI FindResourceA(HANDLE,const char*,const char*); IMP HANDLE WINAPI LoadResource(HANDLE,HANDLE);
IMP void* WINAPI LockResource(HANDLE); IMP u32 WINAPI SizeofResource(HANDLE,HANDLE);
IMP HANDLE WINAPI CreateToolhelp32Snapshot(u32,u32); IMP BOOL WINAPI Process32First(HANDLE,void*); IMP BOOL WINAPI Process32Next(HANDLE,void*);
IMP HANDLE WINAPI OpenProcess(u32,BOOL,u32); IMP BOOL WINAPI QueryFullProcessImageNameA(HANDLE,u32,char*,u32*);
IMP void* WINAPI VirtualAllocEx(HANDLE,void*,u32,u32,u32); IMP BOOL WINAPI VirtualFreeEx(HANDLE,void*,u32,u32);
IMP BOOL WINAPI WriteProcessMemory(HANDLE,void*,const void*,u32,u32*);
IMP HANDLE WINAPI CreateRemoteThread(HANDLE,void*,u32,void*,void*,u32,u32*);
IMP u32 WINAPI WaitForSingleObject(HANDLE,u32); IMP BOOL WINAPI GetExitCodeThread(HANDLE,u32*);
IMP u32 WINAPI GetLastError(void); IMP void WINAPI ExitProcess(u32); IMP u32 WINAPI SetFilePointer(HANDLE,long,long*,u32);
/* ---- user32 / gdi32 / comdlg32 / shell32 ---- */
typedef LRESULT (WINAPI *WNDPROC)(HWND,u32,WPARAM,LPARAM);
typedef struct { u32 cbSize, style; WNDPROC proc; int cbCls, cbWnd; HANDLE inst, icon, cursor, bg; const char *menu, *cls; HANDLE iconSm; } WNDCLASSEXA;
typedef struct { HWND hwnd; u32 msg; WPARAM w; LPARAM l; u32 time; long x, y, priv; } MSG;
IMP u16 WINAPI RegisterClassExA(const WNDCLASSEXA*);
IMP HWND WINAPI CreateWindowExA(u32,const char*,const char*,u32,int,int,int,int,HWND,HANDLE,HANDLE,void*);
IMP LRESULT WINAPI DefWindowProcA(HWND,u32,WPARAM,LPARAM);
IMP BOOL WINAPI GetMessageA(MSG*,HWND,u32,u32); IMP BOOL WINAPI TranslateMessage(const MSG*); IMP LRESULT WINAPI DispatchMessageA(const MSG*);
IMP BOOL WINAPI IsDialogMessageA(HWND,MSG*); IMP void WINAPI PostQuitMessage(int);
IMP LRESULT WINAPI SendMessageA(HWND,u32,WPARAM,LPARAM); IMP int WINAPI MessageBoxA(HWND,const char*,const char*,u32);
IMP BOOL WINAPI SetWindowTextA(HWND,const char*); IMP int WINAPI GetWindowTextA(HWND,char*,int);
IMP HANDLE WINAPI LoadCursorA(HANDLE,const char*); IMP HANDLE WINAPI LoadIconA(HANDLE,const char*);
IMP BOOL WINAPI ShowWindow(HWND,int); IMP BOOL WINAPI UpdateWindow(HWND); IMP HANDLE WINAPI GetSysColorBrush(int);
IMP BOOL WINAPI EnableWindow(HWND,BOOL);
IMP HANDLE WINAPI GetStockObject(int);
IMP HANDLE WINAPI CreateFontA(int,int,int,int,int,u32,u32,u32,u32,u32,u32,u32,u32,const char*);
typedef struct { u32 size; HWND owner; HANDLE inst; const char *filter; char *custFilter; u32 maxCust, filterIndex; char *file; u32 maxFile;
  char *fileTitle; u32 maxFileTitle; const char *initDir, *title; u32 flags; u16 fileOff, extOff; const char *defExt; LPARAM cust;
  void *hook; const char *tmpl; void *res1; u32 res2, flagsEx; } OPENFILENAMEA;
IMP BOOL WINAPI GetOpenFileNameA(OPENFILENAMEA*);
#pragma pack(push,1)   /* shellapi.h packs SHFILEOPSTRUCT to 1 byte on 32-bit Windows */
typedef struct { HWND hwnd; u32 func; const char *from, *to; u16 flags; BOOL aborted; void *maps; const char *title; } SHFILEOPSTRUCTA;
#pragma pack(pop)
IMP int WINAPI SHFileOperationA(SHFILEOPSTRUCTA*);

/* no-CRT helpers (clang may emit memset/memcpy for struct init) */
void *memset(void *d,int c,u32 n){ u8 *p=d; while(n--) *p++=(u8)c; return d; }
void *memcpy(void *d,const void *s,u32 n){ u8 *p=d; const u8 *q=s; while(n--) *p++=*q++; return d; }
int _fltused=0;
static u32 slen(const char *s){ u32 n=0; while(s[n]) n++; return n; }
static void scpy(char *d,const char *s){ while((*d++=*s++)); }
static void scat(char *d,const char *s){ scpy(d+slen(d),s); }
static char lc(char c){ return (c>='A'&&c<='Z')? (char)(c+32) : c; }
static int sieq(const char *a,const char *b){ while(*a && lc(*a)==lc(*b)){ a++; b++; } return lc(*a)==lc(*b); }
static void dirOf(char *d,const char *path){ scpy(d,path); u32 n=slen(d); while(n && d[n-1]!='\\' && d[n-1]!='/') n--; d[n]=0; } /* keeps trailing '\' */
static const char *baseOf(const char *p){ const char *b=p; for(;*p;p++) if(*p=='\\'||*p=='/') b=p+1; return b; }
static int exists(const char *p){ return GetFileAttributesA(p)!=NOFILE; }
static void utoa_(u32 v,char *o){ char t[12]; int n=0; do{ t[n++]=(char)('0'+v%10); v/=10; }while(v); while(n) *o++=t[--n]; *o=0; }

/* ---- SHA-256 ---- */
static const u32 K[64]={0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,
 0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
 0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,
 0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,0x19a4c116,0x1e376c08,
 0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};
typedef struct { u32 h[8]; u8 buf[64]; u32 nbuf; u32 lenLo, lenHi; } SHA;
#define ROR(x,n) (((x)>>(n))|((x)<<(32-(n))))
static void shaBlock(SHA *s,const u8 *p){ u32 w[64],a,b,c,d,e,f,g,h,i;
  for(i=0;i<16;i++) w[i]=(u32)p[i*4]<<24|(u32)p[i*4+1]<<16|(u32)p[i*4+2]<<8|p[i*4+3];
  for(i=16;i<64;i++){ u32 s0=ROR(w[i-15],7)^ROR(w[i-15],18)^(w[i-15]>>3), s1=ROR(w[i-2],17)^ROR(w[i-2],19)^(w[i-2]>>10); w[i]=w[i-16]+s0+w[i-7]+s1; }
  a=s->h[0];b=s->h[1];c=s->h[2];d=s->h[3];e=s->h[4];f=s->h[5];g=s->h[6];h=s->h[7];
  for(i=0;i<64;i++){ u32 t1=h+(ROR(e,6)^ROR(e,11)^ROR(e,25))+((e&f)^(~e&g))+K[i]+w[i], t2=(ROR(a,2)^ROR(a,13)^ROR(a,22))+((a&b)^(a&c)^(b&c));
    h=g;g=f;f=e;e=d+t1;d=c;c=b;b=a;a=t1+t2; }
  s->h[0]+=a;s->h[1]+=b;s->h[2]+=c;s->h[3]+=d;s->h[4]+=e;s->h[5]+=f;s->h[6]+=g;s->h[7]+=h; }
static void shaInit(SHA *s){ static const u32 iv[8]={0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19};
  for(int i=0;i<8;i++) s->h[i]=iv[i]; s->nbuf=0; s->lenLo=s->lenHi=0; }
static void shaAdd(SHA *s,const u8 *p,u32 n){ u32 o=s->lenLo; s->lenLo+=n<<3; if(s->lenLo<o) s->lenHi++; s->lenHi+=n>>29;
  while(n){ s->buf[s->nbuf++]=*p++; n--; if(s->nbuf==64){ shaBlock(s,s->buf); s->nbuf=0; } } }
static void shaHex(SHA *s,char *out){ u32 hi=s->lenHi, lo=s->lenLo; u8 pad=0x80, z=0; shaAdd(s,&pad,1); while(s->nbuf!=56) shaAdd(s,&z,1);
  u8 L[8]={(u8)(hi>>24),(u8)(hi>>16),(u8)(hi>>8),(u8)hi,(u8)(lo>>24),(u8)(lo>>16),(u8)(lo>>8),(u8)lo}; shaAdd(s,L,8);
  const char *hx="0123456789abcdef"; for(int i=0;i<8;i++) for(int j=0;j<4;j++){ u8 v=(u8)(s->h[i]>>(24-8*j)); *out++=hx[v>>4]; *out++=hx[v&15]; } *out=0; }
static u8 g_io[65536];
static int fileSha(const char *path,char *hex){ HANDLE f=CreateFileA(path,0x80000000u,1|2,0,3,0x80,0); if(f==INVALID) return 0;
  SHA s; shaInit(&s); u32 rd; while(ReadFile(f,g_io,sizeof g_io,&rd,0) && rd) shaAdd(&s,g_io,rd); CloseHandle(f); shaHex(&s,hex); return 1; }

/* ---- facts ---- */
static const char SUPPORTED_SHA[]="decbb52f2d10420aed4ce91f6bf0bf56895d42071d3483847026bebc8b11a57c"; /* ARCHITECTURE.md section 1 */
static const char TITLE[]="Burd's BF42AI Overhaul";
static char g_exe[300], g_selfDir[300];
static HWND g_wnd, g_edit, g_status;

/* does the file contain the needle? (recognises our proxy by its marker string) */
static int fileHas(const char *path,const char *needle){ HANDLE f=CreateFileA(path,0x80000000u,1|2,0,3,0x80,0); if(f==INVALID) return 0;
  u32 n=slen(needle), rd, keep=0, found=0; static u8 b[65536+64];
  while(!found && ReadFile(f,b+keep,65536,&rd,0) && rd){ u32 tot=keep+rd;
    for(u32 i=0;i+n<=tot && !found;i++){ u32 j=0; while(j<n && b[i+j]==(u8)needle[j]) j++; if(j==n) found=1; }
    keep = tot<n-1 ? tot : n-1; memcpy(b,b+tot-keep,keep); }
  CloseHandle(f); return (int)found; }

/* ---- running-game detection ---- */
typedef struct { u32 size, usage, pid, heap, module, threads, parent; long pri; u32 flags; char exe[260]; } PROCESSENTRY32;
/* returns pid of a running process whose image is `path` (0 = none). *unknown set if a same-named process could not be queried */
static u32 findRunning(const char *path,int *unknown){ *unknown=0; u32 pid=0; HANDLE sn=CreateToolhelp32Snapshot(2,0); if(sn==INVALID) return 0;
  PROCESSENTRY32 pe; pe.size=sizeof pe; const char *base=baseOf(path);
  if(Process32First(sn,&pe)) do { if(!sieq(pe.exe,base)) continue;
      HANDLE h=OpenProcess(0x1000,0,pe.pid); char img[300]; u32 sz=sizeof img;
      if(h && QueryFullProcessImageNameA(h,0,img,&sz)){ if(sieq(img,path)) pid=pe.pid; } else *unknown=1;
      if(h) CloseHandle(h);
    } while(!pid && Process32Next(sn,&pe));
  CloseHandle(sn); return pid; }

/* ---- paths for the selected exe ---- */
typedef struct { char dir[300], proxy[300], orig[300], dll[300], aiDir[300]; } Paths;
static void paths(Paths *p){ dirOf(p->dir,g_exe); scpy(p->proxy,p->dir); scat(p->proxy,"dinput8.dll");
  scpy(p->orig,p->dir); scat(p->orig,"dinput8_original.dll"); scpy(p->aiDir,p->dir); scat(p->aiDir,"BF42AI\\");
  scpy(p->dll,p->aiDir); scat(p->dll,"BF42AI.dll"); }
/* ours = the v2 proxy (marker string) or the original BF42AI proxy of 2026-10 (no marker; recognised by its exact SHA-256) */
static const char OLD_PROXY_SHA[]="c2e0a1039c00a94ec2660d1b6d8a718f8a2648ebc269859fe27b920e2c642b4d";
static int isOurs(const char *f){ char hex[65]; if(fileHas(f,"BURDS_BF42AI_OVERHAUL_PROXY")) return 1; return fileSha(f,hex) && sieq(hex,OLD_PROXY_SHA); }

#include "../exesig.h"
/* cached per path: 0 compatible, >0 sites differing, -1 unreadable, -2 layout differs; g_exact = byte-identical to the reference exe */
static int g_sig=-9, g_exact; static unsigned g_sigBad; static char g_sigFor[300];
static void sigRun(void){ if(g_sig!=-9 && sieq(g_sigFor,g_exe)) return; char hex[65];
  g_sig=exesigCheck(g_exe,&g_sigBad); g_exact = g_sig==0 && fileSha(g_exe,hex) && sieq(hex,SUPPORTED_SHA); scpy(g_sigFor,g_exe); }
static int exeSupported(void){ sigRun(); return g_sig==0; }
static void sigText(char *s){ char n[12]; sigRun();
  if(g_sig==0) scat(s, g_exact ? "Game build:  supported (the exact exe BF42AI was made for)\r\n"
                               : "Game build:  compatible (modified exe, but every exe spot the AI uses is unchanged)\r\n");
  else if(g_sig==-1) scat(s,"Game build:  could not read this exe\r\n");
  else if(g_sig==-2) scat(s,"Game build:  NOT compatible - a different BF1942 version (code/data layout differs)\r\n");
  else { scat(s,"Game build:  NOT compatible - "); utoa_((u32)g_sig,n); scat(s,n); scat(s," of "); utoa_(EXESIG_N,n); scat(s,n);
         scat(s," exe spots the AI uses are different\r\n"); } }

static void refresh(void){ char s[1400]; Paths p; GetWindowTextA(g_edit,g_exe,sizeof g_exe); s[0]=0;
  if(!g_exe[0] || !exists(g_exe)){ SetWindowTextA(g_status,"Choose your BF1942.exe with Browse..."); return; }
  paths(&p);
  sigText(s);
  scat(s, exists(p.dll) ? "BF42AI files:  found (BF42AI\\BF42AI.dll)\r\n" : "BF42AI files:  missing - the BF42AI folder must be inside this game folder\r\n");
  int ours = exists(p.proxy) && isOurs(p.proxy);
  if(ours) scat(s,"Status:  ENABLED - the AI loads every time this game starts\r\n");
  else if(exists(p.proxy)) scat(s,"Status:  DISABLED (another mod's dinput8.dll is installed; Enable keeps it working)\r\n");
  else scat(s,"Status:  DISABLED - the game runs unmodified\r\n");
  if(exists(p.orig)) scat(s,"Chained:  dinput8_original.dll (another mod's loader, kept working)\r\n");
  int unk; if(findRunning(g_exe,&unk)) scat(s,"Game:  running\r\n"); else if(unk) scat(s,"Game:  a BF1942.exe is running (location unknown)\r\n");
  SetWindowTextA(g_status,s); }

static void msg(const char *t,u32 icon){ MessageBoxA(g_wnd,t,TITLE,icon); }
static void errMsg(const char *what){ char t[400]; scpy(t,what); scat(t,"\r\n\r\nWindows error code: "); utoa_(GetLastError(),t+slen(t)); msg(t,0x10); }

static int checkCommon(Paths *p,int needDll){ GetWindowTextA(g_edit,g_exe,sizeof g_exe);
  if(!g_exe[0] || !exists(g_exe)){ msg("Choose your BF1942.exe first (Browse...).",0x30); return 0; }
  paths(p); int unk;
  if(findRunning(g_exe,&unk) || unk){ msg("Battlefield 1942 is running. Close the game first, then try again.",0x30); return 0; }
  if(needDll && !exeSupported()){ char t[600]; scpy(t,"This BF1942.exe is not compatible with Burd's BF42AI Overhaul.\r\n\r\n"); sigText(t);
    scat(t,"\r\nThe AI hooks specific spots in the game's code. On this exe they are different, so the AI would refuse to load "
           "(the game would just run normally). Use the 1.61 community master-patch BF1942.exe, or a tweaked version of it.");
    msg(t,0x30); return 0; }
  return 1; }

static int copyAiFolder(Paths *p){
  /* the tool lives in a BF42AI folder; copy that folder into the chosen game folder */
  char from[310], to[310]; u32 n; scpy(from,g_selfDir); n=slen(from); if(n && from[n-1]=='\\') from[--n]=0; from[n+1]=0;
  scpy(to,p->dir); n=slen(to); if(n && to[n-1]=='\\') to[--n]=0; to[n+1]=0;
  SHFILEOPSTRUCTA op; memset(&op,0,sizeof op); op.hwnd=g_wnd; op.func=2 /*FO_COPY*/; op.from=from; op.to=to; op.flags=0x200 /*NOCONFIRMMKDIR*/;
  return SHFileOperationA(&op)==0 && !op.aborted && exists(p->dll); }

static void doEnable(void){ Paths p; if(!checkCommon(&p,1)) return;
  if(!exists(p.dll)){ char selfDll[310]; scpy(selfDll,g_selfDir); scat(selfDll,"BF42AI.dll");
    if(!exists(selfDll)){ msg("BF42AI.dll was not found next to this tool or in the game's BF42AI folder.",0x10); return; }
    if(MessageBoxA(g_wnd,"This game folder has no BF42AI folder yet.\r\n\r\nCopy the BF42AI folder (the one this tool is in) into the game folder now?",TITLE,0x20|4)!=6) return;
    if(!copyAiFolder(&p)){ msg("Copying the BF42AI folder failed or was cancelled.",0x10); return; } }
  int moved=0;
  if(exists(p.proxy) && !isOurs(p.proxy)){   /* another mod's dinput8.dll: keep it, chained through the proxy */
    if(exists(p.orig)){ msg("Both dinput8.dll (another mod) and dinput8_original.dll already exist in the game folder.\r\n"
                            "Remove or rename one of them by hand, then try again.",0x30); return; }
    if(!MoveFileExA(p.proxy,p.orig,0)){ errMsg("Could not rename the existing dinput8.dll."); return; } moved=1; }
  HANDLE r=FindResourceA(0,(const char*)101,(const char*)10 /*RT_RCDATA*/), g=r?LoadResource(0,r):0; void *data=g?LockResource(g):0; u32 sz=r?SizeofResource(0,r):0;
  if(!data || !sz){ msg("Internal error: the loader is missing from this exe.",0x10); return; }
  HANDLE f=CreateFileA(p.proxy,0x40000000u,0,0,2 /*CREATE_ALWAYS*/,0x80,0); u32 wr=0;
  if(f==INVALID){ errMsg("Could not write dinput8.dll to the game folder."); if(moved) MoveFileExA(p.orig,p.proxy,0); return; }
  BOOL ok=WriteFile(f,data,sz,&wr,0); CloseHandle(f);
  if(!ok || wr!=sz){ errMsg("Writing dinput8.dll failed."); DeleteFileA(p.proxy); if(moved) MoveFileExA(p.orig,p.proxy,0); refresh(); return; }
  refresh();
  msg(moved ? "Enabled. The AI will load the next time you start the game.\r\n\r\nYour other mod's dinput8.dll was renamed to dinput8_original.dll and still loads."
            : "Enabled. The AI will load the next time you start the game.",0x40); }

static void doDisable(void){ Paths p; if(!checkCommon(&p,0)) return;
  if(!(exists(p.proxy) && isOurs(p.proxy))){ msg("Burd's BF42AI Overhaul is not enabled for this game - nothing to disable.",0x40); return; }
  if(!DeleteFileA(p.proxy)){ errMsg("Could not remove dinput8.dll from the game folder."); return; }
  int restored=0; if(exists(p.orig)){ if(MoveFileExA(p.orig,p.proxy,0)) restored=1; else errMsg("Could not rename dinput8_original.dll back to dinput8.dll."); }
  refresh();
  msg(restored ? "Disabled. The game runs without the AI again; your other mod's dinput8.dll was put back."
               : "Disabled. The game runs without the AI again. Your BF42AI files were left in place; Enable turns it back on.",0x40); }

static void doInject(void){ Paths p; GetWindowTextA(g_edit,g_exe,sizeof g_exe);
  if(!g_exe[0] || !exists(g_exe)){ msg("Choose your BF1942.exe first (Browse...).",0x30); return; }
  paths(&p); int unk; u32 pid=findRunning(g_exe,&unk);
  if(!pid){ msg("This BF1942.exe is not running. Start the game first (or use Enable so the AI loads automatically).",0x30); return; }
  if(!exists(p.dll)){ msg("BF42AI\\BF42AI.dll was not found in this game folder.",0x10); return; }
  if(exists(p.proxy) && isOurs(p.proxy)){ msg("The overhaul is enabled for this game, so the AI was already loaded when the game started.",0x40); return; }
  if(!exeSupported()){ msg("This BF1942.exe is not compatible with Burd's BF42AI Overhaul (see the status box), so the AI would refuse to load.",0x30); return; }
  HANDLE h=OpenProcess(0x43A,0,pid); if(!h){ errMsg("Could not open the game process."); return; }
  u32 n=slen(p.dll)+1; void *mem=VirtualAllocEx(h,0,n,0x3000,4); u32 code=0; int ok=0;
  if(mem && WriteProcessMemory(h,mem,p.dll,n,0)){
    void *ll=GetProcAddress(GetModuleHandleA("kernel32.dll"),"LoadLibraryA");
    HANDLE t=CreateRemoteThread(h,0,0,ll,mem,0,0);
    if(t){ WaitForSingleObject(t,15000); GetExitCodeThread(t,&code); CloseHandle(t); ok=code!=0; } }
  if(mem) VirtualFreeEx(h,mem,0,0x8000); CloseHandle(h);
  if(ok) msg("BF42AI.dll was loaded into the running game.",0x40); else errMsg("Loading BF42AI.dll into the game failed.");
}

static void doBrowse(void){ char f[300]; GetWindowTextA(g_edit,f,sizeof f); char init[300]; dirOf(init,f);
  OPENFILENAMEA o; memset(&o,0,sizeof o); o.size=sizeof o; o.owner=g_wnd; o.filter="Battlefield 1942 (BF1942.exe)\0BF1942.exe\0Programs (*.exe)\0*.exe\0";
  o.filterIndex=1; o.file=f; o.maxFile=sizeof f; o.initDir=init[0]?init:0; o.title="Select your BF1942.exe"; o.flags=0x1000|0x800|0x4; /* FILEMUSTEXIST|PATHMUSTEXIST|HIDEREADONLY */
  if(GetOpenFileNameA(&o)){ SetWindowTextA(g_edit,f); refresh(); } }

enum { ID_EDIT=100, ID_BROWSE, ID_ENABLE, ID_DISABLE, ID_INJECT, ID_EXIT };
static HANDLE g_font, g_bold;
static HWND ctl(const char *cls,const char *txt,u32 style,int x,int y,int w,int h,int id,u32 ex){
  HWND c=CreateWindowExA(ex,cls,txt,0x50000000u|style,x,y,w,h,g_wnd,(HANDLE)(u32)id,GetModuleHandleA(0),0);
  SendMessageA(c,0x30 /*WM_SETFONT*/,(WPARAM)g_font,1); return c; }

static LRESULT WINAPI wndProc(HWND w,u32 m,WPARAM wp,LPARAM lp){
  if(m==1 /*WM_CREATE*/){ g_wnd=w;
    g_font=CreateFontA(-12,0,0,0,400,0,0,0,1,0,0,5,0,"Segoe UI"); g_bold=CreateFontA(-20,0,0,0,700,0,0,0,1,0,0,5,0,"Segoe UI");
    HWND t=ctl("STATIC",TITLE,0,16,10,520,28,0,0); SendMessageA(t,0x30,(WPARAM)g_bold,1);
    ctl("STATIC","Battlefield 1942 executable:",0,16,46,300,18,0,0);
    g_edit=ctl("EDIT",g_exe,0x00010000u|0x80 /*TABSTOP|AUTOHSCROLL*/,16,66,432,24,ID_EDIT,0x200 /*CLIENTEDGE*/);
    ctl("BUTTON","Browse...",0x00010000u,456,65,88,26,ID_BROWSE,0);
    g_status=ctl("STATIC","",0,16,102,528,104,0,0x20000 /*STATICEDGE*/);
    ctl("BUTTON","Enable",0x00010000u|1 /*DEFPUSHBUTTON*/,16,218,120,32,ID_ENABLE,0);
    ctl("BUTTON","Disable",0x00010000u,144,218,120,32,ID_DISABLE,0);
    ctl("BUTTON","Inject into running game",0x00010000u,272,218,172,32,ID_INJECT,0);
    ctl("BUTTON","Exit",0x00010000u,452,218,92,32,ID_EXIT,0);
    ctl("STATIC","Enable installs a small loader (dinput8.dll) next to BF1942.exe, so the AI starts with the game every time. "
                 "Disable removes it and the game runs unmodified. Inject loads the AI into a game that is already running, for that session only.",
        0,16,262,528,48,0,0);
    refresh(); return 0; }
  if(m==0x111 /*WM_COMMAND*/){ u32 id=wp&0xFFFF, code=wp>>16;
    if(id==ID_BROWSE) doBrowse(); else if(id==ID_ENABLE) doEnable(); else if(id==ID_DISABLE) doDisable();
    else if(id==ID_INJECT) doInject(); else if(id==ID_EXIT) PostQuitMessage(0);
    else if(id==ID_EDIT && code==0x200 /*EN_KILLFOCUS*/) refresh();
    return 0; }
  if(m==2 /*WM_DESTROY*/){ PostQuitMessage(0); return 0; }
  return DefWindowProcA(w,m,wp,lp); }

void start(void){
  HANDLE inst=GetModuleHandleA(0); char self[300]; GetModuleFileNameA(0,self,sizeof self); dirOf(g_selfDir,self);
  /* default target: the BF1942.exe one folder up (tool lives in <game>\BF42AI\) */
  scpy(g_exe,g_selfDir); u32 n=slen(g_exe); if(n) n--; while(n && g_exe[n-1]!='\\') n--; g_exe[n]=0; scat(g_exe,"BF1942.exe");
  if(!exists(g_exe)) g_exe[0]=0;
  WNDCLASSEXA wc; memset(&wc,0,sizeof wc); wc.cbSize=sizeof wc; wc.proc=wndProc; wc.inst=inst; wc.cls="BurdsBF42AIOverhaul";
  wc.cursor=LoadCursorA(0,(const char*)32512); wc.icon=LoadIconA(inst,(const char*)1); wc.iconSm=wc.icon; if(!wc.icon) wc.icon=wc.iconSm=LoadIconA(0,(const char*)32512);
  wc.bg=GetSysColorBrush(15 /*COLOR_BTNFACE*/); RegisterClassExA(&wc);
  /* WS_OVERLAPPED|CAPTION|SYSMENU|MINIMIZEBOX; client 560x320 + frame */
  HWND w=CreateWindowExA(0,wc.cls,TITLE,0x00CA0000u,0x80000000,0x80000000,576,360,0,0,inst,0);
  ShowWindow(w,1); UpdateWindow(w);
  MSG m; while(GetMessageA(&m,0,0,0)>0){ if(!IsDialogMessageA(w,&m)){ TranslateMessage(&m); DispatchMessageA(&m); } }
  ExitProcess(0); }
