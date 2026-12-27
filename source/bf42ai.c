/* BF42AI.dll - stage 1 probe for BF1942.exe (sha256 decbb52f...a57c)
 * Verified statically in this exact build:
 *   0x407DC0  __thiscall InputObject::setInput(int idx, float value), ret 8
 *             bounds idx < 0x37, writes float at this+idx*4 when bit idx of
 *             the 64-bit mask at this+0xE0 is set.
 *   AI writers: AIPlanInterpreter code calls it from 0x786220..0x7B9A0D.
 * Hotkeys (only while the game runs):
 *   F6  freeze/unfreeze every bot
 *   F8  pick next bot and freeze it (it is the one that stops)
 *   F9  toggle takeover of target (forward + constant turn, no fire)
 *   F10 dump target's 55 input floats and the indices the AI wrote
 *   F11 trace the next 300 setInput calls on the target (any caller)
 * v2: log of v1 showed AI infantry steers via idx 4/5 (MouseLookX/Y) and
 *     never calls setInput for idx 0/3, so takeover now writes the floats
 *     directly and overrides 4/5.
 */
typedef unsigned int u32; typedef unsigned char u8; typedef int BOOL; typedef void *HANDLE;
u32 g_lsnSkip;   /* v106m FIRELISTENER: skipped calls */
u32 g_aiNullA, g_aiNullB;   /* v104c AINULL counters (stubs near installMove) */
extern u32 g_noArm;   /* v107d */
extern u32 g_noUnit;   /* v107e */
u32 g_lzGuard;   /* v104g LZGUARD counter */
static u32 g_kitGuard=1, g_kitGuardN, g_kitGuardLog, g_kitGuardRot;   /* v104n KIT GUARD (see cmdKitPref) */
static void cmdBotKits(void);   /* v104o */
u32 g_areaNullA, g_areaNullB;   /* v104i AREANULL counters */
#define WINAPI __stdcall
#define IMP __declspec(dllimport)
IMP HANDLE WINAPI CreateFileA(const char*,u32,u32,void*,u32,u32,HANDLE);
IMP BOOL WINAPI WriteFile(HANDLE,const void*,u32,u32*,void*);
IMP BOOL WINAPI ReadFile(HANDLE,void*,u32,u32*,void*);   /* v102k autobrain */
IMP u32 WINAPI GetLastError(void);
IMP BOOL WINAPI CreateProcessA(const char*,char*,void*,void*,BOOL,u32,void*,const char*,void*,void*);
IMP char* WINAPI GetCommandLineA(void); IMP BOOL WINAPI SetEnvironmentVariableA(const char*,const char*);   /* v102x */
IMP BOOL WINAPI SetHandleInformation(HANDLE,u32,u32);   /* v104f */
IMP BOOL WINAPI VirtualProtect(void*,u32,u32,u32*);
IMP u32 WINAPI GetTickCount(void); IMP BOOL WINAPI QueryPerformanceCounter(long long*); IMP BOOL WINAPI QueryPerformanceFrequency(long long*);
IMP u32 WINAPI GetModuleFileNameA(void*,char*,u32);
IMP u32 WINAPI SetFilePointer(HANDLE,long,long*,u32);   /* v105a EXECHECK */
IMP short WINAPI GetAsyncKeyState(int);   /* v105q: a release build reads only '1' / F1 (seatswap), only while the game window has the focus */
IMP void WINAPI keybd_event(u8,u8,u32,u32);   /* v103zy: 'hkeytap' (seat key for the human after a bot freed the driver seat) */
IMP void* WINAPI GetForegroundWindow(void); IMP u32 WINAPI GetWindowThreadProcessId(void*,u32*); IMP u32 WINAPI GetCurrentProcessId(void);   /* v105q keyfocus */
IMP HANDLE WINAPI CreateThread(void*,u32,u32 (WINAPI*)(void*),void*,u32,u32*);
IMP void WINAPI Sleep(u32);
IMP BOOL WINAPI IsBadReadPtr(const void*,u32);
IMP BOOL WINAPI IsBadWritePtr(void*,u32);
IMP void* WINAPI AddVectoredExceptionHandler(u32,int (WINAPI*)(void*));
#ifdef BF42AI_DEV
IMP HANDLE WINAPI OpenThread(u32,BOOL,u32);   /* v105q: the DR0 hardware watch (armWatch) - dev builds only */
IMP u32 WINAPI SuspendThread(HANDLE); IMP u32 WINAPI ResumeThread(HANDLE); IMP BOOL WINAPI GetThreadContext(HANDLE,void*);
IMP BOOL WINAPI SetThreadContext(HANDLE,void*);
#endif
IMP u32 WINAPI GetCurrentThreadId(void); IMP BOOL WINAPI CloseHandle(HANDLE); IMP u32 WINAPI VirtualQuery(const void*,u32*,u32);

#define SETINPUT   0x407DC0u
#define AI_LO      0x786000u
#define AI_HI      0x7BA000u
#define NUM_INPUT  55
#define MAXOBJ     512

static HANDLE g_log = (HANDLE)-1;
u32 g_ret = SETINPUT + 6;

static u32 g_obj[MAXOBJ]; static u8 g_isAI[MAXOBJ]; static int g_nobj;
/* v6 log: 0x7B59C0 / 0x7B5CD0 are called only from EntryTankTurnTo/MoveToObject/MoveTo (tank AI).
   They get the tank object (edx / ecx) and read its matrix via vtable+0x24; row +0x30 = position.
   v7: infantry = InfanteryControl fn 0x7B5420, called from EntryInfanteryMoveTo/MoveToObject;
   its 1st stack arg is soldier->vtable+0x24() (same matrix getter). */
static u32 g_ownerMat[MAXOBJ], g_ownerTick[MAXOBJ]; static u8 g_kind[MAXOBJ];
u32 g_moveObj, g_infMat, g_infArg2, g_infInput, g_infRet, g_infSoldier, g_resetThis, g_resetFlag; u32 g_retD=0x7B4FD5;
static u32 g_resetHits, g_resetZero;
/* v12: hardware write-watchpoint (DR0) on the target's throttle float (input obj +0x0C) */
static u32 g_cn[8][3], g_cnN[8]; /* v50 call chains */
static volatile u32 g_mainTid, g_armReq, g_watchAddr, g_watchRW; /* v61: 1 = DR0 read+write (RW=11), 0 = write only */ static u32 g_wAddr[8], g_wCnt[8]; static float g_wVal[8];
static int g_avLogs;
static u32 dcUs(long long a, long long b);   /* v104j: used by the ray handler above its definition */
static void vehHex(char *b,int *n,u32 v){ for(int i=0;i<8;i++){ u32 d=(v>>(28-4*i))&15; b[(*n)++]=(char)(d<10?'0'+d:'A'+d-10); } }
static int WINAPI veh(void *ep);
static int WINAPI veh(void *ep){ u32 *rec=((u32**)ep)[0]; u32 *ctx=((u32**)ep)[1];
  if(rec[0]==0xC0000005u && g_avLogs<20){ u32 eip=ctx[46], me=(u32)&veh; /* v55: log AVs in game .text or this DLL (IsBadReadPtr's own AVs are in kernel32) */
    if((eip>=0x401000 && eip<0x8C3000) || (eip>me-0x40000 && eip<me+0x40000)){ char b[96]; int n=0; const char *t="CRASH? AV eip=";
      while(*t) b[n++]=*t++; vehHex(b,&n,eip); t=" rw="; while(*t) b[n++]=*t++; vehHex(b,&n,rec[5]); t=" addr="; while(*t) b[n++]=*t++; vehHex(b,&n,rec[6]);
      t=" esp="; while(*t) b[n++]=*t++; vehHex(b,&n,ctx[49]); b[n++]='\r'; b[n++]='\n'; u32 w; g_avLogs++; if(g_log!=(HANDLE)-1) WriteFile(g_log,b,(u32)n,&w,0);
      /* v104i: registers and the top of the stack (return addresses) - one crash is then enough to trace it */
      static int inReg; if(!inReg && g_log!=(HANDLE)-1){ inReg=1; char c[420]; int m=0; static const char *nm[7]={"CRASHREG eax="," ecx="," edx="," ebx="," esi="," edi="," ebp="}; static const int ix[7]={44,43,42,41,40,39,45};
        for(int r=0;r<7;r++){ t=nm[r]; while(*t) c[m++]=*t++; vehHex(c,&m,ctx[ix[r]]); } t=" stack"; while(*t) c[m++]=*t++;
        u32 sp=ctx[49]; if(sp>0x10000u && !(sp&3)) for(int r=0;r<24;r++){ c[m++]=' '; vehHex(c,&m,((u32*)sp)[r]); }
        c[m++]='\r'; c[m++]='\n'; WriteFile(g_log,c,(u32)m,&w,0); inReg=0; } } return 0; }
  if(rec[0]!=0x80000004u || !(ctx[5]&1)) return 0;          /* STATUS_SINGLE_STEP from DR0 */
  u32 a=rec[3]; ctx[5]=0; int k; for(k=0;k<8 && g_wAddr[k] && g_wAddr[k]!=a;k++){}
  if(k<8){ g_wAddr[k]=a; g_wCnt[k]++; g_wVal[k]=(g_watchAddr && !g_watchRW)?*(float*)g_watchAddr:0; } /* v62: v61 crashed - with a READ watch this read re-triggered DR0 inside the handler (recursion) */
  /* v50: v49 watch - the only writer is 0x4A266B inside setTransform 0x4A25F0 (copies a whole matrix, vt slot +0x40).
     At that point [Esp+0x8C] = its return address (sub esp,0x80 + 3 pushes). Record the call chain. CONTEXT: Esp = ctx[49]. */
  if(a>=0x4A25F0 && a<0x4A2700){ u32 sp=ctx[49], c3[3]={0,0,0}; int n=0;
    c3[n++]=*(u32*)(sp+0x8C); /* stack above esp in the same thread: always mapped; no IsBadReadPtr inside the exception handler */
    for(u32 q=sp+0x90; n<3 && q<sp+0x400; q+=4){ u32 v=*(u32*)q; if(v>=0x401000 && v<0x8C3000) c3[n++]=v; }
    int j; for(j=0;j<8 && g_cnN[j] && !(g_cn[j][0]==c3[0]&&g_cn[j][1]==c3[1]&&g_cn[j][2]==c3[2]);j++){}
    if(j<8){ if(!g_cnN[j]){ g_cn[j][0]=c3[0]; g_cn[j][1]=c3[1]; g_cn[j][2]=c3[2]; } g_cnN[j]++; } }
  else { u32 sp=ctx[49], c3[3]={0,0,0}; int n=0; /* v53: other writers - HEURISTIC chain: first 3 .text-looking stack values (may include stale ones) */
    for(u32 q=sp; n<3 && q<sp+0x200; q+=4){ u32 v=*(u32*)q; if(v>=0x401000 && v<0x8C3000) c3[n++]=v; }
    int j; for(j=0;j<8 && g_cnN[j] && !(g_cn[j][0]==c3[0]&&g_cn[j][1]==c3[1]&&g_cn[j][2]==c3[2]);j++){}
    if(j<8){ if(!g_cnN[j]){ g_cn[j][0]=c3[0]; g_cn[j][1]=c3[1]; g_cn[j][2]=c3[2]; } g_cnN[j]++; } }
  return -1; }
#ifdef BF42AI_DEV
static void armWatch(u32 addr){ if(!g_mainTid) return; HANDLE t=OpenThread(0x1A,0,g_mainTid); if(!t) return;   /* SUSPEND|GET|SET_CONTEXT */
  static u32 ctx[180]; SuspendThread(t); ctx[0]=0x10010; if(GetThreadContext(t,ctx)){ ctx[1]=addr; ctx[6]=addr?(g_watchRW?0xF0001u:0xD0001u):0; ctx[5]=0; SetThreadContext(t,ctx); }
  ResumeThread(t); CloseHandle(t); }
#endif
u32 g_retA=0x7B59C5, g_retB=0x7B5CD6, g_retC=0x7B5428;
static u32 g_lastPosLog; static float g_snap[NUM_INPUT]; static int g_snapOk;
/* v14: at 0x7B5420 entry edi = soldier object (callers do mov ecx,edi; call [vt+0x24]; edi callee-saved) */
static u32 g_soldierVt = 0x936BA0u, g_matDelta; static int g_deltaBad;   /* v103za: PRESET (was learned in onInfPost = the InfanteryControl hook 0x7B5420,
   which runs only when the NATIVE AI drives a soldier). s8t16 FACT [V]: REGFAIL stage 4 (soldierMat) for every perception object until line
   'SOLDIER object vtable=0x00936BA0', then all REGOK within 30 ms; handle / resolveHandle / realOf were fine from the start. 0x936BA0 [V REFERENCE
   'World object vt 0x936BA0', same exe for every mod]. */
static volatile int g_scanReq, g_scanDone; static u32 g_found[64]; static int g_nfound; static u32 g_player;
/* v17: soldier getter 0x750010 = ecx=[ecx+0x3C]; jmp [vt+0x3C]. Validate the chain, then call the game's getter. */
static int inText(u32 a){ return a>=0x401000 && a<0x8C3000; }
static int inRdata(u32 a){ return a>=0x8C3000 && a<0x952000; }
typedef float *(__attribute__((thiscall)) *GetMat2)(void*);
static u32 g_aiSoldier[MAXOBJ];
static u32 g_pb[32], g_pbVt[32], g_pv[32], g_pvT[32], g_pl[32], g_plT[32], g_other[32]; static int g_npb;
static float *soldierMat(u32 o){
  if(IsBadReadPtr((void*)o,0x40) || *(u32*)o!=g_soldierVt) return 0;
  u32 x=*(u32*)(o+0x3C); if(!x || IsBadReadPtr((void*)x,4)) return 0;
  u32 xv=*(u32*)x; if(!inRdata(xv) || IsBadReadPtr((void*)(xv+0x3C),4) || !inText(*(u32*)(xv+0x3C))) return 0;
  u32 gv=*(u32*)(g_soldierVt+0x1C); if(!inText(gv)) return 0;
  float *m=((GetMat2)gv)((void*)o); if(!m || IsBadReadPtr(m,64)) return 0; return m; }
/* v18: v17 scan found 53 objects with vtable 0x936BA0 (4 bots, rest incl. static map objects),
   so the type alone cannot identify the player. F7 now snapshots them, rescans every 2 s for 10 s
   while the user walks, and reports which non-bot objects moved. */
static volatile int g_autoFind; /* v29: re-find player automatically after death (v28 log: 'PLAYER object gone') */
static float g_bx[64],g_bz[64],g_moved[64]; static u32 g_baseAddr[64]; static int g_nbase; static volatile int g_rescanLeft, g_moveReport;
static void baseline(void){ g_nbase=0; for(int i=0;i<g_nfound;i++){ float *m=soldierMat(g_found[i]); if(!m) continue;
    g_baseAddr[g_nbase]=g_found[i]; g_bx[g_nbase]=m[12]; g_bz[g_nbase]=m[14]; g_moved[g_nbase]=0; g_nbase++; } }
static void accumulate(void){ for(int i=0;i<g_nbase;i++){ float *m=soldierMat(g_baseAddr[i]); if(!m) continue;
    float dx=m[12]-g_bx[i], dz=m[14]-g_bz[i]; float d2=dx*dx+dz*dz; if(d2>g_moved[i]) g_moved[i]=d2; } }
/* v22: v21 logged no player hits; record every queried target instead, with position when derivable */
static u32 g_tObj[64], g_tVt[64], g_tV[64], g_tVT[64], g_tL[64], g_tLT[64]; static int g_nt; static u32 g_cTot;
static float *targetMat(u32 o){ if(!o) return 0; if(!IsBadReadPtr((void*)o,4) && *(u32*)o==g_soldierVt) return soldierMat(o);
  if(!IsBadReadPtr((void*)(o+0x20),4)){ u32 r=*(u32*)(o+0x20); if(r && !IsBadReadPtr((void*)r,4) && *(u32*)r==g_soldierVt) return soldierMat(r); } return 0; }
static int isAISoldier(u32 o){ for(int i=0;i<g_nobj;i++) if(g_aiSoldier[i]==o) return 1; return 0; }
static int plausible(float *m){ for(int i=0;i<16;i++){ float v=m[i]; if(v!=v || v>100000.0f || v<-100000.0f) return 0; }
  return m[15]>0.99f && m[15]<1.01f; }        /* 4x4 world matrix: last element 1.0 */
static void scanSoldiers(void){ u32 a=0x10000, mbi[7]; g_nfound=0;
  while(a<0x7FFE0000 && VirtualQuery((void*)a,mbi,28)){ u32 base=mbi[0], size=mbi[3];
    if(mbi[4]==0x1000 && (mbi[5]==0x04) && mbi[6]==0x20000){ u32 *p=(u32*)base, n=size/4;
      for(u32 i=0;i<n && g_nfound<64;i++) if(p[i]==g_soldierVt){ u32 o=(u32)&p[i]; float *m=soldierMat(o);
          if(m && plausible(m)) g_found[g_nfound++]=o; } }
    a=base+size; } }
static u32 g_target; static int g_takeover; static int g_cursor = -1;
static u32 g_aiWrote[2]; static float g_aiLast[NUM_INPUT];
/* v103zy (USER s8t93: 'make it so if you're in a landing craft and press 1, the bot automatically switches seats if there is an available seat'):
   the key thread counts presses (key-down edges) of '1' (VK 0x31) and F1 (VK 0x70) at all times (no action in the DLL); brain command 'hkeys'
   returns the counts since the last 'hkeys' and clears them. The brain decides (human in a landing craft that a bot drives). */
static volatile long g_hk1, g_hkF1; static u8 g_hkPrev[2]; static volatile int g_tapVk, g_tapScan; static volatile u32 g_tapIgnore;
static u32 g_lastPoll; static u8 g_keyPrev[8]; static volatile long g_f5, g_f4; static int g_trace; static int g_freezeAll;

void *memset(void *d, int c, u32 n){ u8 *p=d; while(n--) *p++=(u8)c; return d; }

/* ---- tiny logging ---- */
static char g_buf[512]; static int g_len;
static char g_pkt[60000]; static int g_plen, g_toPkt; /* v42: bridge packets reuse the log formatters */
static void puts_(const char *s){ if(g_toPkt){ while(*s && g_plen<59900) g_pkt[g_plen++]=*s++; return; } while(*s && g_len < 500) g_buf[g_len++] = *s++; }
static void hex_(u32 v){ char t[11]="0x"; for(int i=0;i<8;i++){ u32 n=(v>>(28-4*i))&15; t[2+i]=(char)(n<10?'0'+n:'A'+n-10);} t[10]=0; puts_(t); }
static void int_(int v){ char t[12]; int i=11; t[i]=0; u32 u = v<0 ? (u32)-v : (u32)v; do{ t[--i]=(char)('0'+u%10); u/=10; }while(u); if(v<0) t[--i]='-'; puts_(t+i); }
static void flt_(float f){ if(f!=f){ puts_("nan"); return; } if(f<0){ puts_("-"); f=-f; } if(f>1e9f){ puts_("big"); return; }
  int ip=(int)f; int fr=(int)((f-(float)ip)*1000.0f+0.5f); if(fr>=1000){ ip++; fr-=1000; }
  int_(ip); puts_("."); if(fr<100) puts_("0"); if(fr<10) puts_("0"); int_(fr); }
/* v106g LOGSHARE (s8t420; FACT [V BF42AI.log of the 00:50 + 13:36 rounds on v106f: 33 lines, 1658 bytes - no AUTOBRAIN / PERCEPTION / FLY line]:
   the game runs '+restart 1' - the first (menu) process's DLL created BF42AI.log with share mode READ only and still held it when the restarted
   game process's DLL loaded, so that CreateFile failed and the whole round had no DLL log). NOW: the log is truncated once (share READ|WRITE|
   DELETE), then written through an APPEND-only handle (two processes never write over each other); a process that cannot open it at load (an
   older DLL holds it) retries every 0.5 s from flush_ and opens it without truncating (LOGLATE line) [D] */
static char g_logPath[264]; static u32 g_logTry;
static void logOpen_(int trunc){ if(trunc){ HANDLE t=CreateFileA(g_logPath,0x40000000,7,0,2,0x80,0); if(t==(HANDLE)-1) return; CloseHandle(t); }
  g_log=CreateFileA(g_logPath,0x00100004,7,0,4,0x80,0); }
static void flush_(void){ u32 w; puts_("\r\n");
  if(g_log==(HANDLE)-1 && g_logPath[0]){ u32 t=GetTickCount(); if(t-g_logTry>500u){ g_logTry=t; logOpen_(0);
      if(g_log!=(HANDLE)-1){ static const char m_[]="v106g LOGLATE: BF42AI.log was held by another process at load - opened late, the lines before this one are lost\r\n"; WriteFile(g_log,m_,sizeof(m_)-1,&w,0); } } }
  if(g_log!=(HANDLE)-1) WriteFile(g_log,g_buf,(u32)g_len,&w,0); g_len=0; }

/* ---- hotkeys ---- */
static const int g_vk[5]={0x77,0x78,0x79,0x7A,0x75};   /* F8 F9 F10 F11 F6 */
static volatile long g_hits[5];
/* v103zv (USER 2026-11-08: 'disable the debug controls (F6-F9 I believe). I'll need these to use the radio commands'): the F4-F11 debug keys
   (F4 ray test, F5 auto cover, F6 freeze all, F7 find player, F8 spin, F9 test modes, F10 dump, F11 trace) act only when BF42AI\hotkeys.txt
   starts with '1' (default OFF; the file is read once at DLL load). The CAL key latch (records keys, no action) is unchanged. */
static int g_hotkeys;
/* v103l (USER 2026-11-03: '9 on the number row both times' - s8t1 CAL had 0 rows with '9'): CAL sampled GetAsyncKeyState bit 15 (held NOW)
   every 250 ms on foot, so a tap between two samples was lost. The key thread (15 ms) latches every CAL key; calLog ORs and clears the latch. */
static const int g_calVk[15]={0x57,0x53,0x41,0x44,0x26,0x28,0x25,0x27,0x45,0x39,0x20,0x01,0x02,0x10,0x11};
static volatile u32 g_calLatch;
/* v105q DEV BUILD FLAG (USER 2026-12-05 'Yes, do it', after the review of DISCUSS_WITH_BURD.md: a DLL in a game that polls the keyboard every
   15 ms, fakes key presses and suspends threads looks like malware to antivirus programs). A release build (build.ps1 default) compiles none of
   the developer tools: the F4-F11 debug keys, the CAL key latch and key bits, the DR0 hardware watch ('watchbot' / 'watchrw' / 'watchpos' /
   'watchin' / 'seatwatch' / automatic SPAWNWATCH; OpenThread / SuspendThread / Get+SetThreadContext are not even imported). build.ps1 -Dev
   defines BF42AI_DEV and builds them as before. What a release build still does with the keyboard: it reads '1' and F1 (seatswap 'hkeys') and
   sends one F1 tap ('hkeytap'); the key thread starts only when switches.txt 'seatswap' is not 0. With 'keyfocus = 1' (default, every build)
   keys are read and the tap is sent only while the foreground window is the game's own: no key is read from another program, and a seat tap
   while the player is alt-tabbed is dropped instead of reaching whatever program has the focus. */
static int g_keyFocus=1;
static int gameFocused(void){ if(!g_keyFocus) return 1; void *w=GetForegroundWindow(); if(!w) return 0; u32 pid=0; GetWindowThreadProcessId(w,&pid); return pid==GetCurrentProcessId(); }
static u32 WINAPI keyThread(void *x){ (void)x; for(;;){
#ifdef BF42AI_DEV
    { u32 lk=0; for(int i=0;i<15;i++) if(GetAsyncKeyState(g_calVk[i])&0x8000) lk|=1u<<i; for(int f=0x70; f<=0x77; f++) if(GetAsyncKeyState(f)&0x8000) lk|=1u<<15; g_calLatch|=lk; }
#endif
    { int fg=gameFocused(); int d1=fg && (GetAsyncKeyState(0x31)&0x8000)!=0, dF=fg && (GetAsyncKeyState(0x70)&0x8000)!=0; int ign=(GetTickCount()<g_tapIgnore);
      if(d1 && !g_hkPrev[0] && !ign) g_hk1++; if(dF && !g_hkPrev[1] && !ign) g_hkF1++; g_hkPrev[0]=(u8)d1; g_hkPrev[1]=(u8)dF;   /* v103zy seat keys; v105q only while focused */
      if(g_tapVk){ int vk=g_tapVk, sc=g_tapScan; g_tapVk=0; if(fg){ g_tapIgnore=GetTickCount()+400; keybd_event((u8)vk,(u8)sc,0,0); Sleep(60); keybd_event((u8)vk,(u8)sc,2,0); } } }   /* v103zy hkeytap: key down 60 ms, up (KEYEVENTF_KEYUP 2); v105q dropped while the game is not focused */
#ifdef BF42AI_DEV
    if(g_hotkeys) for(int i=0;i<5;i++){ int down=(GetAsyncKeyState(g_vk[i])&0x8000)!=0;
      if(down && !g_keyPrev[i]) g_hits[i]++; g_keyPrev[i]=(u8)down; }
    if(g_armReq){ g_armReq=0; armWatch(g_watchAddr); }
    if(g_hotkeys){ int d=(GetAsyncKeyState(0x74)&0x8000)!=0; if(d && !g_keyPrev[6]) g_f5++; g_keyPrev[6]=(u8)d; } /* v31 F5 */
    if(g_hotkeys){ int d=(GetAsyncKeyState(0x73)&0x8000)!=0; if(d && !g_keyPrev[7]) g_f4++; g_keyPrev[7]=(u8)d; } /* v39 F4 */
    if(g_hotkeys){ int d=(GetAsyncKeyState(0x76)&0x8000)!=0; if(d && !g_keyPrev[5]){ if(g_soldierVt){ scanSoldiers(); baseline(); g_rescanLeft=5; } g_scanDone=1; } g_keyPrev[5]=(u8)d; }
    { static u32 lastAuto; u32 ta=GetTickCount(); if(g_autoFind && g_soldierVt && g_rescanLeft==0 && !g_moveReport && ta-lastAuto>3000){ lastAuto=ta; scanSoldiers(); baseline(); g_rescanLeft=5; } }
    { static u32 last; u32 t=GetTickCount(); if(g_rescanLeft>0 && t-last>2000){ last=t; accumulate(); if(--g_rescanLeft==0) g_moveReport=1; } }   /* v105q: auto-find runs only after an F7 find (g_autoFind) */
#endif
    Sleep(15); } }
static int pressed(int slot){ if(g_hits[slot]>0){ g_hits[slot]--; return 1; } return 0; }

typedef float *(__attribute__((thiscall)) *GetMat)(void*);
/* v8: infantry matrix is refreshed rarely (v7 log), so accept up to 10 s; pointer checked before reading */
/* v20: soldiers read live through the game getter (v19 log: 6 of 14 F8 presses missed stale bots) */
/* v105b SEATREG (USER 2026-11-22 'make it so bots that automatically spawn in the C47 / any vehicle automatically exhibit brain behaviour'): a row
   registered while its player sits in a seat (onPlan, seatedSoldier) has no soldier matrix - its position is the seated body's own matrix
   (body+0x74, the v100 seated-target rule) while that player is still seated */
static u8 g_seatReg[MAXOBJ]; static u32 g_seatRegBody[MAXOBJ], g_seatRegN, g_seatRegFail;
static float *seatRegMat(int i){ if(i<0 || i>=MAXOBJ || !g_seatReg[i]) return 0; u32 bo=g_seatRegBody[i];
  if(!bo || IsBadReadPtr((void*)bo,0x420) || *(u32*)bo!=0x8EB128u) return 0; u32 P=*(u32*)(bo+0x418);
  if(!P || IsBadReadPtr((void*)P,0xA0) || *(u32*)P!=0x8C44B0u || *(u32*)(P+0x64)==*(u32*)(P+0x98)) return 0; return (float*)(bo+0x74); }
static float *ownerMat(int i){ if(g_kind[i]==2 && g_aiSoldier[i]){ float *m=soldierMat(g_aiSoldier[i]); if(m) return m; m=seatRegMat(i); if(m) return m; }
  if(!g_ownerMat[i] || GetTickCount()-g_ownerTick[i]>10000 || IsBadReadPtr((void*)g_ownerMat[i],64)) return 0; return (float*)g_ownerMat[i]; }
static void logPos(int i){ float *m=ownerMat(i); puts_("  bot "); hex_(g_obj[i]); puts_(g_kind[i]==2?" INFANTRY":g_kind[i]==1?" TANK":" ?"); puts_(" mat="); hex_(g_ownerMat[i]); if(g_ownerMat[i]){ puts_(" age="); int_((int)(GetTickCount()-g_ownerTick[i])); puts_("ms"); }
  if(!m){ puts_(" (no recent movement)"); flush_(); return; }
  puts_(" m30="); flt_(m[12]); puts_(","); flt_(m[13]); puts_(","); flt_(m[14]);
  puts_(" m20="); flt_(m[8]); puts_(","); flt_(m[9]); puts_(","); flt_(m[10]); flush_(); }
static int idxOf(u32 o){ for(int i=0;i<g_nobj;i++) if(g_obj[i]==o) return i; return -1; }
static void selectNext(void){
  for(int pass=2;pass>=1;pass--)   /* infantry first, then tanks */
  for(int n=0;n<g_nobj;n++){ g_cursor=(g_cursor+1)%g_nobj; if(g_isAI[g_cursor] && g_kind[g_cursor]==pass && ownerMat(g_cursor)){ g_target=g_obj[g_cursor];
      g_takeover=0; g_aiWrote[0]=g_aiWrote[1]=0; puts_("TARGET "); hex_(g_target); flush_(); return; } }
  puts_("TARGET none: no bot with a known position right now"); flush_();
}
/* v19: v18 confirmed the player object (pos tracked the walk, fwd tracked turning; fwd is horizontal).
   F8 now picks the known-position bot closest to the player's facing direction (within ~14 deg). */
/* v23: LOF code (0x7B0D90) does own=resolve(B->vt[0xCC]()), rec=B->vt[0x88](targetHandle), clear = rec[0x14]==0.
   own+0x20 = the bot's soldier object (same layer as g_aiSoldier); player target +0x20 = g_player (v22 log). */
typedef u32 (__attribute__((thiscall)) *Fn0)(void*); typedef u32 (__attribute__((thiscall)) *Fn1)(void*,u32);
static u32 g_perc[MAXOBJ]; static u32 g_playerHandle;
static int g_dpWant[MAXOBJ]; static u32 g_dpFix, g_dpSkip28; static u32 g_pLink;   /* v95: perception links made in onPlan */   /* v93: wanted pose per bot (from 'dpose'), re-applied at every AI tick */
/* v24: v23 log - enemies fighting the player never ran infantry MoveTo, so had no position. Track every
   perception object B with its soldier (realOf(resolve(B->vt[0xCC]()))) and log B vs known input objects. */
static u32 g_pB[64], g_pSold[64]; static int g_npB;
/* v25: v24 showed perc-object minus input-object differs per bot. Search for pointers linking them. */
static void findPtr(const char *what,u32 area,int len,u32 val){ for(int o=-len;o<len;o+=4){ u32 a=area+o; if(IsBadReadPtr((void*)a,4)) continue;
    if(*(u32*)a==val){ puts_("  PTR "); puts_(what); puts_(" at area"); puts_(o<0?"-":"+"); hex_((u32)(o<0?-o:o)); flush_(); } } }
static void findPtr2(const char *what,u32 area,int len,u32 val){ for(int o=0;o<len;o+=4){ u32 a=area+o; if(IsBadReadPtr((void*)a,4)) continue; u32 q=*(u32*)a;
    if(q<0x10000 || IsBadReadPtr((void*)q,0x100)) continue; for(int j=0;j<0x100;j+=4) if(*(u32*)(q+j)==val){ puts_("  PTR2 "); puts_(what); puts_(" [area+"); hex_((u32)o); puts_("]+"); hex_((u32)j); flush_(); } } }
static u32 realOf(u32 o){ if(!o || IsBadReadPtr((void*)(o+0x20),4)) return 0; return *(u32*)(o+0x20); }
static int lofClearH(int k,u32 h);
static int lofClear(int k){ return lofClearH(k,g_playerHandle); }
/* v37: per-bot threat = handle of the target in this bot's own most recent CLEAR line-of-fire query (any enemy, not just the player).
   v36 retest log: player handle never learned (two objects moved identically), so player-based cover never triggered. */
static u32 g_thrH[MAXOBJ], g_thrT[MAXOBJ]; static u32 resolveHandle(u32 h); static u32 g_planReg;   /* v103j: rows registered in onPlan */
static int lofClearH(int k,u32 h){ u32 B=g_perc[k]; if(!B || !h || IsBadReadPtr((void*)B,4)) return -1;
  u32 vt=*(u32*)B; if(!inRdata(vt) || !inText(*(u32*)(vt+0x88))) return -1;
  u32 rec=((Fn1)*(u32*)(vt+0x88))((void*)B,h); if(!rec || IsBadReadPtr((void*)(rec+0x14),1)) return -1;
  return *(u8*)(rec+0x14)==0; }
static int g_cvState, g_cvSide=1, g_cvSwitched; static u32 g_cvT0, g_cvBlockT, g_cvLast; static float g_cvThr, g_cvLook, g_lookSign=1.0f, g_prevErr, g_pfx, g_pfz, g_lastOut; static u32 g_signT; static int g_signKnown; static float g_mx0, g_mz0;
static const char *cvName[]={"WAIT","MOVE","COVER"};
/* v31: per-bot cover state (user: run cover on all enemies, F8 not needed). Globals above are swapped in/out per bot
   so the v28-tested logic is unchanged. g_lookSign/g_signKnown stay shared: UNVERIFIED that all bots turn the same way. */
typedef struct { int st, side, sw; u32 t0, blockT, last; float thr, look, pfx, pfz, lastOut, mx0, mz0; } CV;
/* v48: external control from the brain (ctl command): overrides like cover MOVE, highest priority, expires at g_extUntil */
static u32 g_jumpUntil[MAXOBJ], g_jumpN, g_jumpW;   /* v97 jump (see jumpWrite) */
static u8 g_bseat[MAXOBJ]; static u32 g_bseatKeep, g_bseatBody[MAXOBJ];
static u8 g_ddrv[MAXOBJ], g_ddrvLog[MAXOBJ]; static u32 g_ddrvW, g_ddrvOn, g_ddrvS, g_ddrvSF, g_ddrvT[MAXOBJ]; static void ddrvTick(void);   /* v104d DIRECT DRIVE (see ddrvTick) */ static void inqLog(int force);   /* v104q */
static u32 g_inqOn=1, g_inqCalls, g_inqHad, g_inqEmpty, g_inqPush, g_inqFail, g_inqT, g_inqLogT; static int g_inqN;
static u32 g_inqP[64], g_inqW[64], g_inqIn[64]; static int g_inqK[64]; static u32 g_inqRowHad[MAXOBJ], g_inqRowEmpty[MAXOBJ];
static int g_flyFeed=1; static u32 g_flyFeedN, g_flyFeedLogN; static u8 g_inqFly[64], g_inqStarve[MAXOBJ], g_flyFeedLog[MAXOBJ];   /* v106w FLYFEED (rule at inqMain) */
static int g_gunFeed=1; static u32 g_gunFeedN, g_gunFeedLogN, g_gunAsk; static u8 g_gunStarve[MAXOBJ], g_gunFeedLog[MAXOBJ];   /* v107f GUNFEED (rule at gunFeed) */
static void inqRows(void); static u32 g_inqFix=1, g_inqFixN, g_inqThrN[MAXOBJ], g_inqThrZ[MAXOBJ], g_inqThrMis[MAXOBJ], g_inqStrMis[MAXOBJ]; static float g_inqThrSum[MAXOBJ];   /* v104r */

static int g_adopt; static u32 g_adoptN;   /* v103m: classes left native + 'pull' (see adoptSeat) */ static u32 g_noAdopt = 0;   /* v103x USER 2026-11-05 'no more game AI handoffs': was planes / subs / landing craft (bits 5 6 7 13 14 16) left native */ static int g_forceAdopt; static u32 g_noAdoptN; static void adoptSeat(int i);   /* v102l 'adopt 0|1' (USER 2026-11-01: take over every crew): see adoptSeat() */   /* v98: bot put into a vehicle by 'use' - stays kind 2 / owned (t98d: bot5 became kind 1 and went native) */
static int bseatStale(int i); static void bseatDrop(int i, const char *where);   /* v106s ROWGUARD (defined before adoptSeat) */
static float g_extThr[MAXOBJ], g_extLook[MAXOBJ], g_extFire[MAXOBJ], g_extLy[MAXOBJ]; /* v53: fire (slot 8), MouseLookY (slot 5) */ static u32 g_extUntil[MAXOBJ];
/* v67: per-frame aim controller (user 2026-10-27 14:13: aim too slow / oscillating; run 14:09 AIM lines: yaw error flips sign between
   brain ticks of 300-500 ms because lookX/lookY are RATES held until the next tick). 'aim <i> <dx> <dz> <pitch> <ms>': wanted facing
   = direction (dx,dz) in the same frame as the B row heading atan2(m[8],m[10]); wanted body+0x2B0 pitch in degrees. While active (and ctl
   is on) every lookX/lookY read is computed from the live heading/pitch: lookX = err/(85*tauY) (lookX 1 = ~85 deg/s, heading increases),
   lookY = (pitch-want)/(30*tauP) (lookY 1 = ~-30 deg/s on body+0x2B0). 'aimk <tauY> <tauP>' tunes live (default 0.15 s). */
static float g_aimDx[MAXOBJ], g_aimDz[MAXOBJ], g_aimP[MAXOBJ]; static u32 g_aimUntil[MAXOBJ]; static float g_tauY=0.15f, g_tauP=0.15f;
static float g_lookMax=1.0f; /* v73: clamp for the computed lookX/lookY (was 1; user 20:10: bots turn far too slowly - test whether |look| > 1
   turns faster: 85 deg/s was measured only at lookX = 1, the input is MouseLookX). 'aimk tauY tauP lookMax' */
static u32 g_aimN, g_aimNoBody;
/* v103zs (USER 2026-11-08: bots stop and slowly turn their heads; make turns snappier without hurting aim): FAR-ERROR YAW CAP. The yaw output
   stays e/(85*tauY) clamped lookMax near the target; beyond g_aimFarE degrees the clamp is |e|*g_aimFarK (= a slower proportional slew,
   time constant 1/(85*farK) s), kept within [lookMax, g_aimFast] (lookX linear to 8 = 720 deg/s, REFERENCE row 191/210). The last
   lookMax/farK degrees are approached exactly as before (same overshoot); offline model tools/aimsim.py: 180 deg 1.5-1.6 s -> 0.65-0.77 s. Only while the heading feedback is the CAMERA (aimw 3, srcFwd found): the lookMax 8
   swings of r69 (HANDOFF 2026-10-28) were measured with the GUN-yaw source (quantized +42/-60 offsets). 'aimk tauY tauP lookMax farE farK fast';
   farE 0 = off (old behaviour). g_aimFastN = frames whose output exceeded lookMax. [D] */
static float g_aimFarE=0.0f, g_aimFarK=0.06f, g_aimFast=6.0f; static u32 g_aimFastN;
static float fatan2d(float y, float x){ /* degrees; max error ~0.01 deg range-reduced polynomial (no CRT) */
  float ax=x<0?-x:x, ay=y<0?-y:y; if(ax<1e-12f && ay<1e-12f) return 0.0f;
  float a= ax>ay ? ay/ax : ax/ay, s2=a*a;
  float r=((-0.0464964749f*s2+0.15931422f)*s2-0.327622764f)*s2*a+a;   /* atan(a), a in [0,1] */
  if(ay>ax) r=1.57079637f-r; if(x<0) r=3.14159274f-r; if(y<0) r=-r; return r*57.2957795f; }
/* v69: 'aimt <i> <eye> <chest> <K> <halfW> <halfH> <ms>' = aim at the bot's OWN CURRENT THREAT, read live every frame (same source
   as the B row target: g_thrH -> resolveHandle -> targetMat). A/B run 14:53 (brain Allies vs native Axis): brain-fight hits 6 per 3822
   aimed shots vs 160/3690 in brain-vs-brain - native bots keep moving and the brain's target position is 1 tick (300-500 ms) old.
   Pitch target = elev/K with elev from (own pos.y+eye) to (target pos.y+chest) (fight.py v28/v30b model). Fire (slot 8) is passed only
   while the live gun errors are inside atan(halfW/d) / atan(halfH/d) (min 0.5 deg) - the brain only says 'may fire'. */
static u8 g_aimT[MAXOBJ]; static float g_atEye[MAXOBJ], g_atChest[MAXOBJ], g_atK[MAXOBJ], g_atHW[MAXOBJ], g_atHH[MAXOBJ], g_atEY[MAXOBJ], g_atEP[MAXOBJ];
static u32 g_atOk[MAXOBJ]; static u32 g_fireAsk, g_fireGo, g_atNoTgt;
static float fsqrt(float x){ if(x<=0) return 0; union{float f; u32 u;} v; v.f=x; v.u=0x1FBD1DF5u+(v.u>>1); float y=v.f;
  y=0.5f*(y+x/y); y=0.5f*(y+x/y); y=0.5f*(y+x/y); return y; }
/* v76 (user 21:17: brain bots ignore a human running through them - perception only knew AI bots). FACTS (bf42tool humanfind/humanpos
   21:22-21:26, Stalingrad): 32 player objects (vt 0x8C44B0); exactly ONE has byte P+0xA8 == 0 (id 255, team 2 = the user's side); its
   [P+0x64] = soldier body (vt 0x8EB128, [body+0x418] == P) whose position followed the user's run + jumps (7 m/s, y +0.8).
   Body matrix = body->vt[0x3C] (0x4A2250: recomputes obj+0x74 from the parent when dirty, returns obj+0x74). 'humanp <P hex>' sets it
   (the brain finds P by scanning); the S row then carries the human's position, aimt tb1 20000 aims at it live. */
static u32 g_humanP;
static int g_humanRows=1;   /* s8t347 v105r: switches.txt 'humanrows' (personRows) */
#define PERSON_ROW0 1000      /* s8t347 v105r: person row index = PERSON_ROW0 + player id (personRows); aimt tb1 PERSON_ROW0+1 .. +256 = that person */
static u32 g_personBody[256];   /* s8t347: the body of each person row of the last state packet (0 = no row) */
static u32 g_personP[256];      /* s8t347 v105s: that person's player object (vehList 'pc': who sits in a vehicle) */
static u32 personBody(int row){ int q=row-PERSON_ROW0; if(q<0 || q>=256) return 0; u32 bo=g_personBody[q];
  return (bo && !IsBadReadPtr((void*)bo,0x420) && *(u32*)bo==0x8EB128u) ? bo : 0; }
static float *humanMat(void){ u32 P=g_humanP; if(!P || IsBadReadPtr((void*)P,0xB0) || *(u32*)P!=0x8C44B0u || *(u8*)(P+0xA8)!=0) return 0;
  u32 bo=*(u32*)(P+0x64);
  /* v105e (USER 2026-11-22 19:40 notes: bots missed every shot at the player on the bunker MG42, only rockets connected; [V bf42brain.log 20:01-20:02]
     16 bots fought the Stationary_mg42 itself as a vehicle, its hp 45 -> 29.5): seated, [P+0x64] is the controlled object (the gun PCO), not the soldier
     body -> this returned 0, the S row carried '- - -' and aimt 20000 had no target. The soldier body is then [P+0x98] (the v100 seated-target rule for
     bots, line ~298): its matrix body+0x74 */
  if(bo && !IsBadReadPtr((void*)bo,4) && *(u32*)bo!=0x8EB128u){ u32 b2=*(u32*)(P+0x98);
    if(b2 && !IsBadReadPtr((void*)b2,0x420) && *(u32*)b2==0x8EB128u && *(u32*)(b2+0x418)==P) return (float*)(b2+0x74);
    return 0; }
  if(!bo || IsBadReadPtr((void*)bo,0x420) || *(u32*)bo!=0x8EB128u || *(u32*)(bo+0x418)!=P) return 0;
  u32 f=*(u32*)(0x8EB128u+0x3C); if(!inText(f)) return 0; float *m=(float*)((Fn0)f)((void*)bo); if(!m || IsBadReadPtr(m,64)) return 0; return m; }
static int g_aimTB[MAXOBJ]; /* v72: aimt 8th arg = target bot index + 1 (0/missing = the native threat): aim at that bot's live matrix */
static float g_seatMat[MAXOBJ][16], g_seatOffK[MAXOBJ][3];   /* v100: per shooter: the seat offset of the gun its target sits in (brain: gunseat i x y z, guns_<mod>.json) */
static u32 botBody(int i);
static float *aimTgt(int k){ if(g_aimTB[k]==20000) return humanMat();   /* v76 */
  if(g_aimTB[k]>10000 && g_aimTB[k]<20000){ int j=g_aimTB[k]-10001; u32 hh=(j>=0&&j<g_nobj)?g_thrH[j]:0;   /* v75: target = bot j's NATIVE threat */
    if(!hh || GetTickCount()-g_thrT[j]>15000) return 0; float *tm2=targetMat(resolveHandle(hh)); return (tm2 && !IsBadReadPtr((void*)tm2,64)) ? tm2 : 0; }   /* (e.g. the human player) */
  if(g_aimTB[k]>30000){ int tb=g_aimTB[k]-30001; float *m3=(tb>=0&&tb<g_nobj)?ownerMat(tb):0;   /* v100: target = the gunner of the stationary gun bot tb
       drives (kind-1 row, its matrix = the PCO): seat point = PCO pos + right*x + up*y + fwd*z, seat offset from the brain ('gunseat', guns_<mod>.json) */
    if(!m3 || IsBadReadPtr((void*)m3,64)) return 0; float *o=g_seatMat[k]; for(int q=0;q<16;q++) o[q]=m3[q];
    for(int q=0;q<3;q++) o[12+q]=m3[12+q]+m3[q]*g_seatOffK[k][0]+m3[4+q]*g_seatOffK[k][1]+m3[8+q]*g_seatOffK[k][2]; return o; }
  if(g_aimTB[k]>PERSON_ROW0 && g_aimTB[k]<=PERSON_ROW0+256){ u32 bo=personBody(g_aimTB[k]-1); if(!bo) return 0;   /* s8t347 v105r: a person row - that player's body matrix (body vt[0x3C], as personRows) */
    u32 f=*(u32*)(0x8EB128u+0x3C); if(!inText(f)) return 0; float *m=(float*)((Fn0)f)((void*)bo); return (m && !IsBadReadPtr(m,64)) ? m : 0; }
  if(g_aimTB[k]>0){ int tb=g_aimTB[k]-1; float *m2=(tb<g_nobj)?ownerMat(tb):0;
    if(tb>=0 && tb<g_nobj && g_kind[tb]==2){ u32 bo=botBody(tb);   /* v100: a SEATED target (tank MG gunner, brain gunner): its body, not the vehicle matrix */
      if(bo && !IsBadReadPtr((void*)(bo+0x418),4)){ u32 P=*(u32*)(bo+0x418); if(P && !IsBadReadPtr((void*)P,0xA0) && *(u32*)P==0x8C44B0u && *(u32*)(P+0x64)!=*(u32*)(P+0x98)) return (float*)(bo+0x74); } }
    return (m2 && !IsBadReadPtr((void*)m2,64)) ? m2 : 0; }
  u32 h=g_thrH[k]; if(!h || GetTickCount()-g_thrT[k]>15000) return 0; float *tm=targetMat(resolveHandle(h));
  if(!tm || IsBadReadPtr((void*)tm,64)) return 0; return tm; }
/* v75 (user 20:53: bots shoot ABOVE prone enemies): aim/LOS point = target position + offset for the TARGET's pose, read from its input
   object (slot 28 Lie, 29 Crouch - the slots the brain holds for poses). Offsets from the game's own soldier data (CommonSoldierData.inc
   setPoseCameraPos: standing +0.65, crouching +0.12, lying -0.70 over the position point; setCharacterHeight -1.0): chest = camera - 0.35 for
   stand (0.30) / crouch (-0.23); lying body centre = camera - 0.05 (-0.75) (offsets below the camera are DESIGN). */
static u32 g_tpStand, g_tpCrouch, g_tpLie; static float g_atOff[MAXOBJ];
/* v77 (user 23:08: brain bots do not fire at enemies lying in the road; run 23:06 tgtPose s/c/l 224462/11695/3283 - lying almost never seen):
   v75 read the target's pose from its INPUT slots 28/29 = what the BRAIN holds; the native AI only presses Lie/Crouch briefly (pose
   controller 0x7438E0), so native prone soldiers counted as standing and were aimed 1 m too high. Now the pose comes from the soldier body:
   0x4F6CA0(body) = mode from [body+0x2C0] flags (0x20 -> 1, 0x40 -> 2, else 0), the function soldier->vt[0x9C] (0x7A5790) returns as
   mode+1 (1/2/3); weapons.py measured mode 0/1/2 = stand/crouch/prone (forced poses, 1 sample each). */
typedef int (__attribute__((thiscall)) *PoseFn)(void*); static u32 bodyOf(u32 so); static void census(void);   /* v103 */
static int bodyPose(u32 bo){ if(!bo || IsBadReadPtr((void*)bo,0x2D0) || *(u32*)bo!=0x8EB128u) return -1; int m=((PoseFn)0x4F6CA0)((void*)bo); return (m>=0&&m<=2)?m:-1; }
static u32 g_eyePose[4]; /* v82: shooter eye from its own body pose (0 stand / 1 crouch / 2 prone / 3 unknown -> brain value) */
static float eyeOf(int k){ int ps=bodyPose(bodyOf(g_aiSoldier[k])); g_eyePose[ps<0?3:ps]++;
  /* v82 (a18: 46 brain rounds launched at -0.70 = prone camera while the LOS eye was the brain's 0.65 -> LOS cleared over sandbags, rounds hit them;
     user 15:42). Heights = CommonSoldierData.inc setPoseCameraPos (fight.py POSE_EYE, VERIFIED): 0.65 / 0.12 / -0.70. */
  return ps==0 ? 0.65f : ps==1 ? 0.12f : ps==2 ? -0.70f : g_atEye[k]; }
static u8 g_atPose[MAXOBJ]; static u32 g_dnOk[3], g_dnErr[3], g_dnLos[3], g_goP[3];
static float tgtOff(int k, float *t){ int tb=-1; u32 tbody=0;
  if(g_aimTB[k]==20000){ u32 P=g_humanP; if(P && !IsBadReadPtr((void*)P,0xA0)){ tbody=*(u32*)(P+0x64);
      if(tbody && !IsBadReadPtr((void*)tbody,4) && *(u32*)tbody!=0x8EB128u) tbody=*(u32*)(P+0x98); } }   /* v105e: seated player -> his soldier body */
  else if(g_aimTB[k]>PERSON_ROW0 && g_aimTB[k]<=PERSON_ROW0+256) tbody=personBody(g_aimTB[k]-1);   /* s8t347 v105r: a person row (never an index into the bot arrays) */
  else if(g_aimTB[k]>0 && g_aimTB[k]<=10000){ tb=g_aimTB[k]-1; if(tb>=g_nobj) tb=-1; } else { for(int j=0;j<g_nobj;j++) if(ownerMat(j)==t){ tb=j; break; } }   /* s8t347: + bound */
  if(!tbody && tb>=0) tbody=bodyOf(g_aiSoldier[tb]);
  { int ps=bodyPose(tbody); if(ps>=0){ g_atPose[k]=(u8)ps; if(ps==2){ g_tpLie++; return -0.75f; } if(ps==1){ g_tpCrouch++; return -0.23f; } g_tpStand++; return 0.30f; } }
  g_atPose[k]=0;
  if(tb<0 || !g_obj[tb] || IsBadReadPtr((void*)g_obj[tb],0x78)) return g_atChest[k];
  float *in=(float*)g_obj[tb]; if(in[28]>0.5f){ g_tpLie++; return -0.75f; } if(in[29]>0.5f){ g_tpCrouch++; return -0.23f; } g_tpStand++; return 0.30f; }
static float g_ffW[MAXOBJ], g_ffOm[MAXOBJ]; static u32 g_ffT[MAXOBJ]; static int g_aimFF=1; static u32 g_dnErrMov[3]; /* v78 aim feed-forward */
/* v80 (r60/r61, user 11:59: a brain bot 'looked far left/right' and missed a still target at 3 m): the ROUND recorder showed brain rounds
   leaving 20-80 deg off the BODY heading (ownerMat m[8],m[10]) that this controller steered; r61 GUNYAW search: the gun direction is the
   current WEAPON object's matrix (W+0x74 right, +0x84 up, +0x94 forward; forward x/z = sin/cos of the round yaw on 56/82 samples, no body
   field matched). Current weapon (items.py layout, VERIFIED): idx = char body+0x3E8, id = int[[body+0x3DC]][idx], W = item in the vector
   [body+0x12C, body+0x130) with item+0x48 == id. 'aimw 0|1|2': 0 = body heading (v79), 1 = gun yaw, 2 = gun yaw + gun pitch for the fire gate. */
static int g_aimWMode=1; static u32 g_gunOk, g_gunFb; static float g_gunOffSum; static u32 g_gunOffN;
static float *gunFwd(int k){ u32 body=bodyOf(g_aiSoldier[k]); if(!body || IsBadReadPtr((void*)(body+0x12C),8) || IsBadReadPtr((void*)(body+0x3DC),0x10)) return 0;
  int idx=(int)*(signed char*)(body+0x3E8); if(idx<0 || idx>11) return 0; u32 tab=*(u32*)(body+0x3DC); if(!tab || IsBadReadPtr((void*)tab,48)) return 0;
  int id=((int*)tab)[idx]; if(id==-1) return 0; u32 beg=*(u32*)(body+0x12C), end=*(u32*)(body+0x130); if(!beg || end<beg || end-beg>64 || IsBadReadPtr((void*)beg,end-beg)) return 0;
  for(u32 q=beg;q<end;q+=4){ u32 o=*(u32*)q; if(!o || IsBadReadPtr((void*)o,0xB0)) continue; if(*(int*)(o+0x48)!=id) continue;
    float *f=(float*)(o+0x94); float n=f[0]*f[0]+f[1]*f[1]+f[2]*f[2]; return (n>0.9f && n<1.1f) ? f : 0; }
  return 0; }
static float *srcFwd(int k); static u32 g_srcOk, g_srcFb;   /* v88, defined after the round recorder */
/* v102u: the soldier's CURRENT weapon object (same walk as gunFwd: body+0x3E8 item index -> id table body+0x3DC -> object in body+0x12C list with [o+0x48] == id) */
static u32 curWeap(int k){ u32 body=botBody(k); if(!body || IsBadReadPtr((void*)(body+0x12C),8) || IsBadReadPtr((void*)(body+0x3DC),0x10)) return 0;
  int idx=(int)*(signed char*)(body+0x3E8); if(idx<0 || idx>11) return 0; u32 tab=*(u32*)(body+0x3DC); if(!tab || IsBadReadPtr((void*)tab,48)) return 0;
  int id=((int*)tab)[idx]; if(id==-1) return 0; u32 beg=*(u32*)(body+0x12C), end=*(u32*)(body+0x130); if(!beg || end<beg || end-beg>64 || IsBadReadPtr((void*)beg,end-beg)) return 0;
  for(u32 q=beg;q<end;q+=4){ u32 o=*(u32*)q; if(o && !IsBadReadPtr((void*)o,0xB0) && *(int*)(o+0x48)==id) return o; } return 0; }
/* v102u: rounds left in a weapon (field 42 method: game 0x5394E0 -> ammo container, int per magazine at [c+4]..[c+8]); -2 unknown, -1 unlimited */
static int ammoOf(u32 go){ if(!go || IsBadReadPtr((void*)go,0x200)) return -2; typedef u32 (__attribute__((thiscall)) *AmFn)(void*); u32 c=((AmFn)0x5394E0)((void*)go); int tot=0, unl=0;
  if(!c || IsBadReadPtr((void*)(c+4),8)) return -2; int *b=*(int**)(c+4), *e=*(int**)(c+8);
  if(!b || e<b || e-b>=64 || IsBadReadPtr(b,(u32)((e-b)*4+4))) return -2; for(int *q=b;q<e;q++){ if(*q<0) unl=1; else tot+=*q; } return unl?-1:tot; }
static float g_srcYaw[MAXOBJ]; static u32 g_srcYawT[MAXOBJ];   /* v89: last camera (launch-matrix) yaw per bot from aimLX, for the B row */
static int aimOn(int k){ return k>=0 && g_aimUntil[k] && (int)(g_aimUntil[k]-GetTickCount())>0; }
static float aimLX(int k, float dflt){ if(!aimOn(k)) return dflt; float *m=ownerMat(k); if(!m) return dflt;
  float dx=g_aimDx[k], dz=g_aimDz[k];
  if(g_aimT[k]){ float *t=aimTgt(k); if(!t){ g_atNoTgt++; g_atOk[k]=0; return dflt; } dx=t[12]-m[12]; dz=t[14]-m[14];
    float d=fsqrt(dx*dx+dz*dz); if(d<0.5f) d=0.5f; g_atOff[k]=tgtOff(k,t); g_aimP[k]=fatan2d((t[13]+g_atOff[k])-(m[13]+eyeOf(k)), d)/g_atK[k];   /* body+0x2B0 target */
    g_atOk[k]=GetTickCount(); }
  float h=fatan2d(m[8],m[10]); float *sf = g_aimWMode==3 ? srcFwd(k) : 0; if(g_aimWMode==3){ if(sf) g_srcOk++; else g_srcFb++; }
  if(sf){ h=fatan2d(sf[0],sf[2]); g_srcYaw[k]=h; g_srcYawT[k]=GetTickCount(); }   /* v88; v89 cache */
  else if(g_aimWMode){ float *gf=gunFwd(k); if(gf){ float gh=fatan2d(gf[0],gf[2]), dd=gh-h; while(dd>180.0f) dd-=360.0f; while(dd<-180.0f) dd+=360.0f;
      g_gunOffSum+= dd<0?-dd:dd; g_gunOffN++; h=gh; g_gunOk++; } else g_gunFb++; }   /* v80 */
  float w=fatan2d(dx,dz), e=w-h; while(e>180.0f) e-=360.0f; while(e<-180.0f) e+=360.0f;
  if(g_aimT[k]) g_atEY[k]=e;
  /* v78 (user 01:57: a strafing target is missed, then the bot pauses 1-2 s before it locks on again): the proportional controller
     (turn rate = e/tauY) trails a target moving at bearing rate om by om*tauY (10 m, 5 m/s sideways: ~2.3 deg > fire tolerance ~1.4 deg
     -> gate 'aimErr' until the target stops). Feed-forward: add om*tauY to e. om = bearing rate to the target, EMA over frames. */
  if(g_aimT[k]){ u32 nt=GetTickCount(), dtm=nt-g_ffT[k];
    if(g_ffT[k] && dtm>=10 && dtm<300){ float dw=w-g_ffW[k]; while(dw>180.0f) dw-=360.0f; while(dw<-180.0f) dw+=360.0f;
      g_ffOm[k]=0.6f*g_ffOm[k]+0.4f*(dw*1000.0f/(float)dtm); g_ffW[k]=w; g_ffT[k]=nt; }
    else if(!g_ffT[k] || dtm>=300){ g_ffW[k]=w; g_ffT[k]=nt; g_ffOm[k]=0.0f; } }
  else g_ffT[k]=0;
  float v=(e+((g_aimFF && g_aimT[k])?g_ffOm[k]*g_tauY:0.0f))/(85.0f*g_tauY); g_aimN++;
  float cap=g_lookMax;   /* v103zs far-error cap (camera source only) */
  if(sf && g_aimFarE>0.0f){ float ae=e<0?-e:e; if(ae>g_aimFarE){ cap=ae*g_aimFarK; if(cap>g_aimFast) cap=g_aimFast; if(cap<g_lookMax) cap=g_lookMax; } }
  if(v>g_lookMax || v<-g_lookMax){ if(cap>g_lookMax) g_aimFastN++; }
  return v>cap?cap:(v<-cap?-cap:v); }
/* v102g (s6t8-s6t10: 4 of 5 PRONE rocket launches left -2.2..+6.2 deg off the planned pitch, crouch/stand within 0.06): the pitch loop steers
   body+0x2B0 = look pitch RELATIVE TO THE BODY; 'aimpw i 1 K' switches bot i to the CAMERA's world pitch (srcFwd, the launch matrix) converted
   to the same raw units (raw = world deg / K), so a tilted body cannot bend the shot. Fallback to body+0x2B0 when the camera is not found. */
static u8 g_aimPW[MAXOBJ]; static float g_aimPWK[MAXOBJ]; static u32 g_pwOk, g_pwFb;
/* v106z RECOILHOLD (s8t490; FACT [V 8 server rounds 2026-12-21, 1063 ROUND lines]: the first round of a burst leaves 0.09 deg over the aim point, the 2nd 0.23, from the 3rd on 0.31-0.39 - at 110 m 0.6 m, over a crouching man's
   head; every map, both teams, 90 % of all fire is beyond 50 m). The pitch controller below is proportional (rate = error / 0.15 s): a kick of 0.33 deg per round stands 0.35 deg over the aim for the whole burst. RULE: the launch hook sees
   where each round really went; the hold point comes down by RC_GAIN of that error (RC_MIN..RC_MAX deg), stays RC_HOLD_MS after the last round and is gone at RC_END_MS. A new burst of the same weapon starts (after its first round)
   with RC_MEM of what the last burst of RC_MEM_N+ rounds had settled to. The fire gate still tests the real error. Switch recoilhold (0 = as v106y) */
#define RC_GAIN 0.5f
#define RC_MIN -0.3f
#define RC_MAX 1.5f
#define RC_ERR_MAX 3.0f
#define RC_HOLD_MS 500u
#define RC_END_MS 1200u
#define RC_MEM 0.9f
#define RC_MEM_N 5
static int g_recoilHold=1; static float g_rcB[MAXOBJ], g_rcL[MAXOBJ]; static u32 g_rcT[MAXOBJ], g_rcW[MAXOBJ], g_rcN; static int g_rcC[MAXOBJ];
static float rcBias(int k, u32 now){ if(!g_recoilHold || !g_rcT[k]) return 0.0f; u32 a=now-g_rcT[k]; if(a>=RC_END_MS) return 0.0f; return a<=RC_HOLD_MS ? g_rcB[k] : g_rcB[k]*(float)(RC_END_MS-a)/(float)(RC_END_MS-RC_HOLD_MS); }
static void rcLearn(int k, u32 w, float ep, u32 now){ if(!g_recoilHold) return; if(w!=g_rcW[k]){ g_rcW[k]=w; g_rcL[k]=0; g_rcT[k]=0; } if(ep>RC_ERR_MAX || ep<-RC_ERR_MAX){ g_rcT[k]=0; return; }
  int nw=!g_rcT[k] || now-g_rcT[k]>=RC_END_MS; if(nw) g_rcC[k]=0; g_rcC[k]++;
  float b=(nw ? RC_MEM*g_rcL[k] : rcBias(k,now))+RC_GAIN*ep; if(b>RC_MAX) b=RC_MAX; if(b<RC_MIN) b=RC_MIN; g_rcB[k]=b; g_rcT[k]=now?now:1; g_rcN++; if(g_rcC[k]>=RC_MEM_N) g_rcL[k]=b; }
static float *srcFwd(int k);
static float pitchLook(int k, u32 body){ float lk=*(float*)(body+0x2B0); if(!g_aimPW[k]) return lk;
  float *f=srcFwd(k); if(!f){ g_pwFb++; return lk; } g_pwOk++; float K=(g_aimPWK[k]>0.1f||g_aimPWK[k]<-0.1f)?g_aimPWK[k]:2.5f;   /* signed: raw = world deg / K */
  return fatan2d(f[1],fsqrt(f[0]*f[0]+f[2]*f[2]))/K; }
static float aimLY(int k, float dflt){ if(!aimOn(k) || !g_aiSoldier[k]) return dflt; u32 so=g_aiSoldier[k];
  if(IsBadReadPtr((void*)(so+0x3C),4)){ g_aimNoBody++; return dflt; } u32 body=*(u32*)(so+0x3C);
  if(!body || IsBadReadPtr((void*)body,0x2B4) || *(u32*)body!=0x8EB128){ g_aimNoBody++; return dflt; }
  float lk=pitchLook(k,body);   /* v102g */
  if(g_aimT[k]) g_atEP[k]=(lk-g_aimP[k])*g_atK[k];   /* gun pitch error, degrees */
  if(g_aimT[k] && g_aimWMode==2){ float *gf=gunFwd(k); if(gf) g_atEP[k]=fatan2d(gf[1],fsqrt(gf[0]*gf[0]+gf[2]*gf[2]))-g_aimP[k]*g_atK[k]; }   /* v80: measured gun pitch */
  float rb=(g_aimT[k] && !g_aimPW[k]) ? rcBias(k,GetTickCount())/g_atK[k] : 0.0f;   /* v106z RECOILHOLD */
  float v=(lk-g_aimP[k]+rb)/(30.0f*g_tauP); return v>g_lookMax?g_lookMax:(v<-g_lookMax?-g_lookMax:v); }
static u32 g_spwBody, g_spwT0, g_spwN, g_spwLast; static float *g_spwM, g_spwX, g_spwY, g_spwZ; static int g_spwId;
static void cmdPlayers(void); /* v104b */ static void armSpw(u32 P,u32 body,float *m,const char *tag); static void cmdSpawnPref(const char *p); static void cmdSpawnResv(const char *p);   /* v104c */ static void cmdSpawnGroups(void); static void cmdChat(const char *p); static void cmdRadio(const char *p); static void cmdRadios(const char *p); static void cmdKits(void); static void cmdKitPref(const char *p); static int nameOf(u32 P, char *out, int mx); static u32 bodyOf(u32 so); static int bestRay(float *st,float *v,float *pos,float *nrm,float *dist,u32 *obj,u32 ign);
/* v73 (user 20:07: brain bots shoot into walls / at nothing): fire also needs a LIVE line of fire, checked here every 100 ms per bot with the
   same ray as 'rayx' (game thread): shooter eye (pos.y + eye) -> target chest (pos.y + chest), 0.3 m short; clear = no hit, or a soldier body
   (vt 0x8EB128) within the last 1.5 m. The brain's own visibility ray is 0.3 s old and aimed at its copy of the target position. */
static u32 g_losLow;
static u32 g_losT[MAXOBJ], g_losRays, g_losBlocked; static u8 g_losOk[MAXOBJ]; static int g_losGate=1; /* v74: 'losgate 0|1' (A/B: does the in-hook ray disturb hit registration?) */
static int losOk(int k, float *m, float *t){ u32 now=GetTickCount(); if(now-g_losT[k]<100) return g_losOk[k]; g_losT[k]=now; g_losRays++;
  float st[3]={m[12], m[13]+eyeOf(k), m[14]}, v[3]={t[12]-st[0], t[13]+g_atOff[k]-st[1], t[14]-st[2]}; float L=fsqrt(v[0]*v[0]+v[1]*v[1]+v[2]*v[2]);
  if(L<1.0f){ g_losOk[k]=1; return 1; } float f=(L-0.3f)/L; v[0]*=f; v[1]*=f; v[2]*=f;
  float pos[3],n[3],d; u32 o; int hit=bestRay(st,v,pos,n,&d,&o,bodyOf(g_aiSoldier[k]));
  int ok= hit==0 || (o && !IsBadReadPtr((void*)o,4) && *(u32*)o==0x8EB128 && d>=L-1.8f);
  /* v76: v75's second ray from 'gun height' removed - MUZZLE log 21:18 (Stalingrad): projectiles start at the shooter's CAMERA height
     (dy +0.65 standing 22/60, -0.70 prone; = setPoseCameraPos), so the eye ray is the line of fire. */
  if(!ok) g_losBlocked++; g_losOk[k]=(u8)ok; return ok; }
static u32 g_geH[10], g_geN; static float g_geSum, g_geFF; static u32 g_goT[MAXOBJ];   /* v85: last gate-open tick per bot */   /* v84: yaw error (deg, + = target right of the gun) at each gate-open, /window in 10 bins */
/* v105f (USER 2026-11-22 'Mid Range Aim'; [V bf42brain.log 19:40, 257 gated brain rounds RNDX]: live yaw error at launch median 0.08 deg, deciles
   0.17 / 0.25 / 0.46 - 12 % of gate-opens were 0.25-0.5 deg off; ROUND 40-80 m: aim error median 0.26 deg vs the body half-width 0.24 deg at 59 m):
   the yaw floor of the fire tolerance (v24: 0.5 deg = atan(HALF_W/d) at 33 m) let rounds leave beside the body beyond ~33 m. Floors now
   g_gateMinY 0.25 deg (= HALF_W at 66 m) / g_gateMinP 0.5 deg (pitch floor unchanged); 'gatemin y p' sets them (0.05..2 deg) and replies. [D] */
static float g_gateMinY=0.25f, g_gateMinP=0.5f;
static float aimFire(int k, float want){ if(!aimOn(k) || !g_aimT[k] || want<=0.0f) return want; g_fireAsk++;
  float *m=ownerMat(k), *t=aimTgt(k); int pz=g_atPose[k]<3?g_atPose[k]:0; if(!m || !t || !g_atOk[k] || GetTickCount()-g_atOk[k]>200){ g_dnOk[pz]++; return 0.0f; }
  float dx=t[12]-m[12], dz=t[14]-m[14], d=fsqrt(dx*dx+dz*dz); if(d<0.5f) d=0.5f;
  float ty=fatan2d(g_atHW[k],d), tp=fatan2d(g_atHH[k],d); if(ty<g_gateMinY) ty=g_gateMinY; if(tp<g_gateMinP) tp=g_gateMinP;
  float ey=g_atEY[k]<0?-g_atEY[k]:g_atEY[k], ep=g_atEP[k]<0?-g_atEP[k]:g_atEP[k];
  if(ey<ty && ep<tp){ if(g_losGate && !losOk(k,m,t)){ g_dnLos[pz]++; return 0.0f; } g_fireGo++; g_goP[pz]++; g_goT[k]=GetTickCount();
    { float r=g_atEY[k]/ty; int bn=(int)((r+1.0f)*5.0f); if(bn<0) bn=0; if(bn>9) bn=9; g_geH[bn]++; g_geSum+=g_atEY[k]; g_geFF+=g_ffOm[k]*g_tauY; g_geN++; }   /* v84 aim study */
    return want; } g_dnErr[pz]++; if(g_ffOm[k]>10.0f || g_ffOm[k]<-10.0f) g_dnErrMov[pz]++; return 0.0f; }
/* v71: 'mv <i> <x> <z> <speed> <ms>' = walk toward world point (x,z) while facing anywhere (fire on the move, user 18:42). movetest
   19:00 (bot26): Throttle(3) -1 -> 3.28 m BACKWARD in 1.5 s; Yaw(0) +1 -> 4.00 m to the RIGHT (side = (fz,-fx)), heading unchanged;
   Roll(2) no movement. Per frame: d = unit vector to the point, f = (m8,m10) normalized, r = (fz,-fx): Throttle = speed*(d.f),
   Yaw(strafe) = speed*(d.r); both 0 within 0.7 m. One bot measured -> strafe sign UNVERIFIED on more bots (the brain logs it). */
static float g_mvX[MAXOBJ], g_mvZ[MAXOBJ], g_mvS[MAXOBJ]; static u32 g_mvUntil[MAXOBJ]; static u32 g_mvN;
static int mvOn(int k){ return k>=0 && g_mvUntil[k] && (int)(g_mvUntil[k]-GetTickCount())>0; }
/* v90 'wp <i> <ms> <r> x1 z1 [x2 z2 ... up to WPMAX]': per-frame WAYPOINT FOLLOWER (t1 trace: brain ticks 0.2-0.4 s, bots ~3 m/s
   passed 0.5 m stair nodes between ticks and fell off landings). Each frame: advance past points within r; face the current point
   through the aim code (aimLX/aimLY, level pitch); forward throttle only (no strafe) = cos(heading err), 0 when the error is over
   40 deg (turn at the point, not past it); past the last point: throttle 0. v90b: no slow zone, reach-only advance, place kept on resend. */
#define WPMAX 6
static float g_wpTau=0.25f, g_wpLook=1.0f, g_wpGate=0.766f, g_wpLA=0.0f;   /* v92: g_wpLA = pure-pursuit lookahead (m), 0 = steer at the point (v91) */
static float g_wpAX[MAXOBJ], g_wpAZ[MAXOBJ]; static int g_wpAimOmni=1; static u32 g_wpOmniN;   /* v103zs, see wpVec */
static float g_wpBrD=0.0f, g_wpBrCos=0.5f, g_wpBrV=2.5f, g_wpStrT=0.0f;   /* v92: corner brake distance (m, 0 off) / turn sharper than acos(BrCos) /
   brake only above BrV m/s; strafe toward the path line when off it by more than StrT m (0 off). All via 'wpk' (args 5-8). */
static float g_wpPX[MAXOBJ], g_wpPZ[MAXOBJ], g_wpV[MAXOBJ]; static u32 g_wpPT[MAXOBJ]; static u32 g_wpBrN, g_wpStrN;   /* v92: start of the current segment (last reached point, or the bot position when a list starts) */   /* v91: follower turn gain / turn clamp (lookX 1 = ~85 deg/s) / throttle gate (cos of the
   heading error) - tunable with 'wpk tau lookMax gateCos'; defaults = v90c */
static float g_wpX[MAXOBJ][WPMAX], g_wpZ[MAXOBJ][WPMAX], g_wpR[MAXOBJ]; static int g_wpN[MAXOBJ], g_wpI[MAXOBJ]; static u32 g_wpUntil[MAXOBJ];
static u32 g_wpFrames, g_wpAdv, g_wpEnd, g_wpTurn;
static int wpOn(int k){ return k>=0 && g_wpUntil[k] && (int)(g_wpUntil[k]-GetTickCount())>0; }
/* v94 (pre11 bot4 descent stall: heading swung 88 deg LEFT in 0.18 s while the next points were to the right - brain samples (0.1-0.2 s) cannot
   show why): PER-FRAME TRACE of the wp follower, LOGGING ONLY (no control output changes). wpVec runs 2-3x per frame (setInput hook l.~978,
   input read l.~1133/~1160) -> a sample is stored only when position/heading/index/list changed or >= 50 ms passed. 8 slots (bots, LRU) x 512
   samples. 'wptr <k> <seq>' returns this bot's samples from sequence number seq (0 = oldest kept), oldest first, max WPT_MAXREP per reply. */
#define WPT_SLOTS 8
#define WPT_N 512
#define WPT_MAXREP 360
typedef struct { u32 t; float x,y,z,hd,cam,gun,lx,tx,tz; signed char fwd,side; unsigned short fl; unsigned char wi,wn,thr,ev; } WpS;
static WpS g_wpt[WPT_SLOTS][WPT_N]; static int g_wptK[WPT_SLOTS]; static u32 g_wptW[WPT_SLOTS], g_wptLast[WPT_SLOTS], g_wptRecN; static unsigned char g_wpEv[MAXOBJ];
static int wptSlot(int k, int make){ int lru=0; for(int s=0;s<WPT_SLOTS;s++){ if(g_wptK[s]==k+1) return s; if(g_wptLast[s]<g_wptLast[lru]) lru=s; }
  if(!make) return -1; for(int s=0;s<WPT_SLOTS;s++) if(!g_wptK[s]){ lru=s; break; } g_wptK[lru]=k+1; g_wptW[lru]=0; return lru; }
static void wptRec(int k, float *m, float lx, float thr, float tx, float tz){ int s=wptSlot(k,1); u32 now=GetTickCount(); g_wptLast[s]=now;
  float hd=fatan2d(m[8],m[10]); unsigned char wi=(unsigned char)g_wpI[k], ev=g_wpEv[k];
  if(g_wptW[s]){ WpS *q=&g_wpt[s][(g_wptW[s]-1)%WPT_N]; if(!ev && q->x==m[12] && q->z==m[14] && q->hd==hd && q->wi==wi && now-q->t<50) return; }
  WpS *o=&g_wpt[s][g_wptW[s]%WPT_N]; g_wptW[s]++; g_wptRecN++; g_wpEv[k]=0;
  o->t=now; o->x=m[12]; o->y=m[13]; o->z=m[14]; o->hd=hd; o->lx=lx; o->tx=tx; o->tz=tz; o->wi=wi; o->wn=(unsigned char)g_wpN[k]; o->thr=(unsigned char)(thr>0.5f); o->ev=ev;
  union { u32 u; float f; } nq; nq.u=0x7FC00000u; float nan_=nq.f; o->cam=nan_; o->gun=nan_; o->fwd=0; o->side=0; o->fl=0;
  { float *f=srcFwd(k); if(f) o->cam=fatan2d(f[0],f[2]); }   /* camera (launch-matrix object), known only after the bot's first round (v88) */
  { float *f=gunFwd(k); if(f) o->gun=fatan2d(f[0],f[2]); }
  { u32 b=bodyOf(g_aiSoldier[k]); if(b && !IsBadReadPtr((void*)(b+0x416),2) && !IsBadReadPtr((void*)(b+0x5E8),2)){ o->fwd=*(signed char*)(b+0x5E9); o->side=*(signed char*)(b+0x5E8); o->fl=*(unsigned short*)(b+0x416); } } }   /* REFERENCE 2.3: ramp bytes, flags 0x40 ground / 0x4000 airborne */
static int wpVec(int k, float *thr, float *str){ float *m=ownerMat(k); if(!m) return 0;
  float dx=0, dz=0, d=0;
  while(g_wpI[k]<g_wpN[k]){ int i=g_wpI[k]; dx=g_wpX[k][i]-m[12]; dz=g_wpZ[k][i]-m[14]; d=fsqrt(dx*dx+dz*dz);
    int pass=0;
    if(g_wpLA>0.0f){ float sx=g_wpX[k][i]-g_wpAX[k], sz=g_wpZ[k][i]-g_wpAZ[k], L2=sx*sx+sz*sz;   /* v92: passed the END of the CURRENT segment
         (projection t >= 1, sequential index - never a jump to another point by xz proximity, so stacked flights are safe) */
      if(L2>1e-4f && ((m[12]-g_wpAX[k])*sx+(m[14]-g_wpAZ[k])*sz)>=L2) pass=1; }
    if(d>=g_wpR[k] && !pass) break; g_wpAX[k]=g_wpX[k][i]; g_wpAZ[k]=g_wpZ[k][i]; g_wpI[k]++; g_wpAdv++; }   /* v90b: only REACHING a point advances (p1: an xz 'passed' rule skipped the top of a
       switch-back flight - the landing point is 0.5 m beside it, 1.5 m higher - and steered bots sideways into the wall) */
  *str=0.0f;
  if(g_wpI[k]>=g_wpN[k]){ *thr=0.0f; g_extLook[k]=0.0f; g_wpEnd++; { int n=g_wpN[k]; wptRec(k,m,0.0f,0.0f, n>0?g_wpX[k][n-1]:0.0f, n>0?g_wpZ[k][n-1]:0.0f); } return 1; }   /* v94 */
  if(g_wpLA>0.0f){   /* v92 pure pursuit: aim at the point g_wpLA metres along the path from the bot's projection on the current segment */
    int i=g_wpI[k]; float ax=g_wpAX[k], az=g_wpAZ[k], sx=g_wpX[k][i]-ax, sz=g_wpZ[k][i]-az, L=fsqrt(sx*sx+sz*sz);
    float t= L>1e-3f ? ((m[12]-ax)*sx+(m[14]-az)*sz)/(L*L) : 1.0f; if(t<0) t=0; if(t>1) t=1;
    float px=ax+t*sx, pz=az+t*sz, left=g_wpLA, tx=g_wpX[k][i], tz=g_wpZ[k][i]; float rem=(1.0f-t)*L;
    if(rem>=left){ tx=px+(L>1e-3f?sx/L:0)*left; tz=pz+(L>1e-3f?sz/L:0)*left; }
    else { left-=rem; int j=i; while(j+1<g_wpN[k] && left>0.0f){ float ux=g_wpX[k][j+1]-g_wpX[k][j], uz=g_wpZ[k][j+1]-g_wpZ[k][j], ul=fsqrt(ux*ux+uz*uz);
             if(ul>=left){ tx=g_wpX[k][j]+ux/ul*left; tz=g_wpZ[k][j]+uz/ul*left; left=0.0f; break; } left-=ul; j++; tx=g_wpX[k][j]; tz=g_wpZ[k][j]; } }
    dx=tx-m[12]; dz=tz-m[14]; d=fsqrt(dx*dx+dz*dz); if(d<1e-3f){ dx=g_wpX[k][i]-m[12]; dz=g_wpZ[k][i]-m[14]; d=fsqrt(dx*dx+dz*dz); if(d<1e-3f) d=1e-3f; } }
  dx/=d; dz/=d;
  float fx=m[8], fz=m[10], n=fsqrt(fx*fx+fz*fz); if(n<1e-4f){ *thr=0.0f; return 1; } fx/=n; fz/=n;
  /* v103zs (USER 2026-11-08 'bots stop and slowly turn'; sim s8t71 WP2DNOTURN: flanking bots under the follower with aim on): while the per-frame
     aim is on, slot 4 reads aimLX, not g_extLook (setInput hook / ctlWrite) - the follower cannot turn the body, and its heading gate kept the
     throttle 0 whenever the aim faced > acos(gateCos) away from the point (REFERENCE 'aim' row: do NOT gate walking on body heading while aim is
     on). Then walk toward the point with the body-frame throttle+strafe vector, the same rule as mvVec (fight.py moves this way while aiming).
     'wpk' arg 9 (aimOmni 0/1, only when given); default 1. [D] */
  if(g_wpAimOmni && aimOn(k)){ *thr=dx*fx+dz*fz; *str=dx*fz-dz*fx; g_wpOmniN++; g_wpFrames++; wptRec(k,m,0.0f,*thr,g_wpX[k][g_wpI[k]],g_wpZ[k][g_wpI[k]]); return 1; }
  /* v90c (wptest: the borrowed aim controller - aim mode 3, tauY 0.08, lookMax 1.5 - swung the heading -52..+63 deg around the target and never
     settled; 65% of follower frames were 'turning'): own proportional turn from the BODY heading, the brain mover's rule (lookX 1 = ~85 deg/s,
     positive raises the heading), gain WP_TAU, clamp 1. Written to g_extLook, which slot 4 reads while no aim is active. */
  { float e=fatan2d(dx,dz)-fatan2d(fx,fz); while(e>180.0f) e-=360.0f; while(e<-180.0f) e+=360.0f;
    float lx=e/(85.0f*g_wpTau); g_extLook[k]= lx>g_wpLook?g_wpLook:(lx<-g_wpLook?-g_wpLook:lx); }
  float c=dx*fx+dz*fz; float t= c>g_wpGate ? 1.0f : 0.0f; if(t==0.0f) g_wpTurn++;
  { u32 now=GetTickCount(), dtm=now-g_wpPT[k];   /* v92: speed estimate (m/s) from the owner position, updated every >= 50 ms */
    if(g_wpPT[k]==0 || dtm>500){ g_wpPT[k]=now; g_wpPX[k]=m[12]; g_wpPZ[k]=m[14]; }
    else if(dtm>=50){ float ux=m[12]-g_wpPX[k], uz=m[14]-g_wpPZ[k]; g_wpV[k]=fsqrt(ux*ux+uz*uz)*1000.0f/(float)dtm; g_wpPT[k]=now; g_wpPX[k]=m[12]; g_wpPZ[k]=m[14]; } }
  { int i=g_wpI[k];   /* v92 corner brake: near a point whose turn to the next point is sharp, no throttle while faster than BrV */
    if(g_wpBrD>0.0f && i+1<g_wpN[k]){ float ix=g_wpX[k][i]-g_wpAX[k], iz=g_wpZ[k][i]-g_wpAZ[k], ox=g_wpX[k][i+1]-g_wpX[k][i], oz=g_wpZ[k][i+1]-g_wpZ[k][i];
      float li=fsqrt(ix*ix+iz*iz), lo=fsqrt(ox*ox+oz*oz), px=g_wpX[k][i]-m[12], pz=g_wpZ[k][i]-m[14];
      if(li>1e-3f && lo>1e-3f && (ix*ox+iz*oz)/(li*lo)<g_wpBrCos && fsqrt(px*px+pz*pz)<g_wpBrD && g_wpV[k]>g_wpBrV){ t=0.0f; g_wpBrN++; } } }
  if(g_wpStrT>0.0f){ int i=g_wpI[k]; float sx=g_wpX[k][i]-g_wpAX[k], sz=g_wpZ[k][i]-g_wpAZ[k], L2=sx*sx+sz*sz;   /* v92 strafe back to the line A->P */
    if(L2>0.09f){ float tt=((m[12]-g_wpAX[k])*sx+(m[14]-g_wpAZ[k])*sz)/L2; if(tt<0) tt=0; if(tt>1) tt=1;
      float ex=g_wpAX[k]+tt*sx-m[12], ez=g_wpAZ[k]+tt*sz-m[14];
      if(ex*ex+ez*ez>g_wpStrT*g_wpStrT){ float side=ex*fz-ez*fx; *str= side>0 ? 1.0f : -1.0f; g_wpStrN++; } } }   /* right = (fz,-fx), REFERENCE 3.2 */   /* v90b: no slow zone (p1: throttle 0.35-0.6 stalled
       bots 0.5-0.8 m short of points for 8 s; trace data: thr 0.25 median 0 m/s) - full throttle when facing within 40 deg, else turn */
  *thr=t; g_wpFrames++; wptRec(k,m,g_extLook[k],t,g_wpX[k][g_wpI[k]],g_wpZ[k][g_wpI[k]]); return 1; }   /* v94 */
static int mvVec(int k, float *thr, float *str){ if(wpOn(k)) return wpVec(k,thr,str); if(!mvOn(k)) return 0; float *m=ownerMat(k); if(!m) return 0;
  float dx=g_mvX[k]-m[12], dz=g_mvZ[k]-m[14], d=fsqrt(dx*dx+dz*dz); if(d<0.7f){ *thr=0; *str=0; return 1; }
  float fx=m[8], fz=m[10], n=fsqrt(fx*fx+fz*fz); if(n<1e-4f) return 0; fx/=n; fz/=n; dx/=d; dz/=d;
  *thr=g_mvS[k]*(dx*fx+dz*fz); *str=g_mvS[k]*(dx*fz-dz*fx); g_mvN++; return 1; }
static float mvThr(int k, float dflt){ float t,s_; return mvVec(k,&t,&s_) ? t : dflt; }
static float mvStr(int k, float dflt){ float t,s_; return mvVec(k,&t,&s_) ? s_ : dflt; }
/* v72: SHOT RECORDER for brain-side hearing (user 14:07: bots hear gunshots). Soldier body vtable 0x8EB128 slot 0x98 = 0x4F8C40, the
   input-event handler (Ghidra: event 6 = Fire, from input slot 8; MedPack/RepairPack heal/repair is also event 6). The slot is replaced by
   evHook, which records (body, tick) at most once per 200 ms per body and calls the original. 'shots <from>' -> new records. */
#define SHOTMAX 256
static u32 g_shotBody[SHOTMAX], g_shotT[SHOTMAX], g_shotN, g_lsB[64], g_lsT[64];
typedef void (__attribute__((thiscall)) *EvFn)(void*, int, u32);
static EvFn g_origEv;
static void __attribute__((thiscall)) evHook(void *self, int ev, u32 p){
  if(ev==6){ u32 b=(u32)self, t=GetTickCount(); int h=(int)((b>>4)&63);
    if(g_lsB[h]!=b || t-g_lsT[h]>200){ g_lsB[h]=b; g_lsT[h]=t; int k=(int)(g_shotN%SHOTMAX); g_shotBody[k]=b; g_shotT[k]=t; g_shotN++; } }
  g_origEv(self,ev,p); }
/* v79: ROUND RECORDER (user 11:45: a brain medic's MP18 rounds hit the ground in front of the user - no log recorded misses).
   Weapon fire routine 0x53CDB0 (this=ebp=weapon): spread is added to the velocity vector [esp+0x24..0x2C] (0x53CF06-0x53D0AC: forward x
   template velocity +0x4E4 plus random offsets along the matrix right/up rows), the launch matrix sits at [esp+0x38] (right +0x38, up +0x48,
   forward +0x58, position +0x68, 16-byte rows), shooter speed is added at 0x53D543 when template +0x3FC == 1, then at 0x53D584
   [proj+0x60]->vt[0x40](&velocity). Hook there (6 bytes 8B 17 8D 44 24 24): record weapon, projectile owner id (+0x120), team (+0x144),
   position, matrix forward (aim, no spread) and velocity (with spread) per round. 'rounds <from>' returns them. */
#define RNDMAX 512
static u32 g_rnN, g_rnP[RNDMAX], g_rnW[RNDMAX], g_rnOwn[RNDMAX], g_rnTeam[RNDMAX], g_rnT[RNDMAX]; static float g_rnV[RNDMAX][9];
u32 g_retRnd=0x53D58A;
/* v85 (user 16:20: bots miss ~2 ft right; v84 gateE n=994 meanE -0.01 deg - the gate is not biased): LAUNCH-FRAME AIM LOG. For a
   round from an AI bot (shooter = the bot whose current weapon object (gunFwd) is this round's weapon W) record, in the same frame:
   round forward yaw, gunFwd yaw, body heading, bearing to the DLL aim target, last gate error atEY, ms since its last gate-open,
   aimOn/aimT. 'rndx <from>' returns them. Logging only. */
/* v87 LAUNCH-MATRIX SOURCE (d5-e2 rndx: standing rounds leave on the body heading 61%, the rest at fixed offsets -60/+42 deg; at the
   launch frame round != W+0x94 although the fire path refreshes the weapon matrix). EXE: caller 0x53D9BD-0x53DA27 picks the object whose
   vt[0x3C]() (world matrix getter, 0x4A2250 style: returns obj+0x74) becomes the launch matrix: template+0x3D0 == 1 -> owner path, else
   weapon->0x406840 (interface query) ... else weapon->vt[0x3C]. Hook 0x53DA27 (8B F0 8D 7C 24 3C: eax = that matrix pointer, ebp = W):
   remember the pointer per weapon; onRoundX reports which object it was. Logging only. */
#define LMN 64
static u32 g_lmW[LMN], g_lmP[LMN];
u32 g_retLm=0x53DA2D;
void onLmat(u32 w, u32 mp){ int h=(int)((w>>4)%LMN); g_lmW[h]=w; g_lmP[h]=mp; }
__attribute__((naked)) void lmStub(void){ __asm__ volatile(
  "pushal\n\t" "pushl %eax\n\t" "pushl %ebp\n\t" "call _onLmat\n\t" "addl $8,%esp\n\t" "popal\n\t"
  "movl %eax,%esi\n\t" "leal 0x3c(%esp),%edi\n\t" "jmp *_g_retLm\n\t"); }
static u32 vtOf(u32 o){ return (o && !IsBadReadPtr((void*)o,4)) ? *(u32*)o : 0; }
#define RXMAX 256
static u32 g_rxN, g_rxQ[RXMAX], g_rxK[RXMAX], g_rxGo[RXMAX], g_rxFl[RXMAX]; static float g_rxV[RXMAX][5]; static u32 g_rxSk[RXMAX], g_rxSv[RXMAX], g_rxSp[RXMAX]; /* v87 */
/* v88 (f1, 300 brain rounds: the launch matrix ALWAYS came from an object vt 0x8FB838 whose parent [obj+0x50] is the shooter's body
   (vt 0x8EB128); both vt[0x3C] = 0x4A2250 = world = parent world x local [obj+0xF4]) -> remember it per bot from its rounds;
   'aimw 3' steers that object's fresh forward (falls back to gunFwd until the bot's first round / after respawn). */
#define LSRC_VT 0x8FB838u
static u32 g_lsObj[MAXOBJ];
static u32 g_camFound, g_camMiss;
/* v102f (s6t5: 3 of 18 grenades 66-81 deg off - bots without a round since spawn had no camera object yet, so 'aimw 3' and B field 19 used the
   HELD ITEM's matrix, which moves in the throw wind-up): find the camera in the body's children ([o+0xF0] first child, [c+0x54] next sibling,
   the game's own child loops 0x4A2190 / 0x4A2340): vt 0x8FB838 with parent [o+0x50] == body. Reads only. */
static u32 camChild(u32 body){ if(!body || IsBadReadPtr((void*)(body+0xF0),4)) return 0; u32 c=*(u32*)(body+0xF0);
  for(int n=0; c && n<64; n++){ if(IsBadReadPtr((void*)c,0x58)) return 0; if(*(u32*)c==LSRC_VT && *(u32*)(c+0x50)==body) return c; c=*(u32*)(c+0x54); } return 0; }
static float *srcFwd(int k){ u32 o=g_lsObj[k]; u32 body=bodyOf(g_aiSoldier[k]);
  if(!o || IsBadReadPtr((void*)o,0xB0) || *(u32*)o!=LSRC_VT || !body || *(u32*)(o+0x50)!=body){ o=camChild(body); if(o){ g_lsObj[k]=o; g_camFound++; } else { g_camMiss++; return 0; } }
  if(!body || *(u32*)(o+0x50)!=body) return 0;
  float *m=((GetMat2)0x4A2250)((void*)o); if(!m || IsBadReadPtr(m,64)) return 0;
  float *f=m+8; float n=f[0]*f[0]+f[1]*f[1]+f[2]*f[2]; return (n>0.9f && n<1.1f) ? f : 0; }
static void onRoundX(u32 w, float *mat, u32 q){ int kk=-1; float *gf=0;
  for(int j=0;j<g_nobj;j++){ if(g_kind[j]!=2 || !g_aiSoldier[j]) continue; float *f=gunFwd(j); if(f && (u32)f==w+0x94){ kk=j; gf=f; break; } }
  if(kk<0) return; int r=(int)(g_rxN%RXMAX); float *m=ownerMat(kk);
  g_rxQ[r]=q; g_rxK[r]=(u32)kk; g_rxGo[r]= g_goT[kk] ? GetTickCount()-g_goT[kk] : 0xFFFFFFFFu;
  g_rxFl[r]=(aimOn(kk)?1u:0u) | (g_aimT[kk]?2u:0u) | (m?4u:0u) | (g_aimWMode<<4) | ((u32)(bodyPose(bodyOf(g_aiSoldier[kk]))+1)<<8);   /* v86: + shooter pose+1 (0 unknown, 1 stand, 2 crouch, 3 prone) */
  g_rxV[r][0]=fatan2d(mat[8],mat[10]); g_rxV[r][1]=fatan2d(gf[0],gf[2]); g_rxV[r][2]= m ? fatan2d(m[8],m[10]) : 999.0f;
  g_rxV[r][3]=999.0f; if(m && g_aimT[kk]){ float *t=aimTgt(kk); if(t) g_rxV[r][3]=fatan2d(t[12]-m[12],t[14]-m[14]); }
  g_rxV[r][4]=g_atEY[kk];
  if(g_aimT[kk] && aimOn(kk) && !g_aimPW[kk]) rcLearn(kk, w, fatan2d(mat[9],fsqrt(mat[8]*mat[8]+mat[10]*mat[10]))-g_aimP[kk]*g_atK[kk], GetTickCount());   /* v106z RECOILHOLD */
  { /* v87: source of the launch matrix: 1 weapon W, 2 soldier body, 3 W's parent (W+0x50), 4 body's parent, 0 other; + its vt and parent vt */
    int h=(int)((w>>4)%LMN); u32 mp = g_lmW[h]==w ? g_lmP[h] : 0, so = mp ? mp-0x74 : 0, body=bodyOf(g_aiSoldier[kk]);
    u32 wp = IsBadReadPtr((void*)(w+0x50),4) ? 0 : *(u32*)(w+0x50), bp = (body && !IsBadReadPtr((void*)(body+0x50),4)) ? *(u32*)(body+0x50) : 0;
    g_rxSk[r] = !so ? 9u : so==w ? 1u : so==body ? 2u : so==wp ? 3u : (bp && so==bp) ? 4u : 0u; g_rxSv[r]=vtOf(so);
    if(so && vtOf(so)==LSRC_VT && body && !IsBadReadPtr((void*)(so+0x50),4) && *(u32*)(so+0x50)==body) g_lsObj[kk]=so;   /* v88 */
    g_rxSp[r] = (so && !IsBadReadPtr((void*)(so+0x50),4)) ? vtOf(*(u32*)(so+0x50)) : 0; }
  g_rxN++; }
void onRound(u32 proj, u32 w, float *vel, float *mat){ int k=(int)(g_rnN%RNDMAX);
  if(IsBadReadPtr((void*)(proj+0x120),0x28)) return;
  g_rnP[k]=proj; g_rnW[k]=w; g_rnOwn[k]=*(u32*)(proj+0x120); g_rnTeam[k]=*(u32*)(proj+0x144); g_rnT[k]=GetTickCount();
  for(int j=0;j<3;j++){ g_rnV[k][j]=mat[12+j]; g_rnV[k][3+j]=mat[8+j]; g_rnV[k][6+j]=vel[j]; } onRoundX(w,mat,g_rnN); g_rnN++; }
__attribute__((naked)) void rndStub(void){ __asm__ volatile(
  "pushal\n\t" "leal 0x58(%esp),%eax\n\t" "pushl %eax\n\t" "leal 0x48(%esp),%eax\n\t" "pushl %eax\n\t" "pushl %ebp\n\t" "pushl %esi\n\t"
  "call _onRound\n\t" "addl $16,%esp\n\t" "popal\n\t" "movl (%edi),%edx\n\t" "leal 0x24(%esp),%eax\n\t" "jmp *_g_retRnd\n\t"); }
/* v79: IMPACT RECORDER (user 11:50: hits leave a decal/puff where the round lands - record the landing point). 0x4AEB60 = hit handler
   (HANDOFF damage formula: args 1 projectile?, 2 hit object, 3/4 vectors, 5 pos, 6/7 materials; reached through a vtable - no direct
   call). Whether terrain hits come through it is UNVERIFIED -> measure: share of rounds (by projectile pointer) with an impact record.
   Entry bytes 83 EC 28 53 55 (sub esp,0x28; push ebx; push ebp). Records this + args 1..7 raw + (v79b) projectile +0xA4 xyz + 3 floats at each of args 3,4,5 (r59: arg 1 = projectile, 219/219; floats at arg5 were NOT the hit point). 'impacts <from>'. */
#define IMPMAX 512
static u32 g_imN, g_imT[IMPMAX], g_imA[IMPMAX][8]; static float g_imPos[IMPMAX][12]; /* v79b: proj +0xA4 xyz, then 3 floats at args 3,4,5 */
u32 g_retImp=0x4AEB65;
static float g_zero3[3];   /* s8t78 audit */
static u32 g_gl;   /* v97: GameLogic (vt 0x8D8DA8) = 'this' of the hit handler 0x4AEB60 (REFERENCE 2.6) - needed for enter/exit */
/* v105v IMPDUP (server developer, for_burd/2_DETAIL.md: Midway rounds with a mine lying on the map had 13,311 impact records for 527 rounds fired -
   most likely a resting projectile reports a collision every frame, and the 512-entry ring then loses real impacts): a record with the same
   projectile, the same hit object and the projectile within 5 cm of where that pair was last recorded, within 200 ms of it (review: was 3 s), is not stored again
   (counted in g_imDup; the pair's clock restarts, so a mine lying still stays out). A flying round hits once and is gone - unchanged. */
static u32 g_imDup, g_imLP[32], g_imLO[32], g_imLT[32]; static float g_imLX[32][3]; static int g_imLI;
static int impDup(u32 pr, u32 ob){ if(!pr || IsBadReadPtr((void*)(pr+0xA4),12)) return 0; float *q=(float*)(pr+0xA4); u32 t=GetTickCount();
  for(int i=0;i<32;i++) if(g_imLP[i]==pr && g_imLO[i]==ob && t-g_imLT[i]<200u){   /* review: 200 ms = frame-by-frame repeats only (a reused projectile address + the same object later is a new impact); the clock restarts, so a resting mine stays out */ float dx=q[0]-g_imLX[i][0], dy=q[1]-g_imLX[i][1], dz=q[2]-g_imLX[i][2];
      if(dx*dx+dy*dy+dz*dz<0.0025f){ g_imLT[i]=t; g_imDup++; return 1; } g_imLT[i]=t; g_imLX[i][0]=q[0]; g_imLX[i][1]=q[1]; g_imLX[i][2]=q[2]; return 0; }
  int i=g_imLI++&31; g_imLP[i]=pr; g_imLO[i]=ob; g_imLT[i]=t; g_imLX[i][0]=q[0]; g_imLX[i][1]=q[1]; g_imLX[i][2]=q[2]; return 0; }
void onImpact(u32 self, u32 *args){ if(!g_gl && self && !IsBadReadPtr((void*)self,4) && *(u32*)self==0x8D8DA8u) g_gl=self; if(impDup(args[0],args[1])) return; int k=(int)(g_imN%IMPMAX); g_imA[k][0]=self; for(int j=0;j<7;j++) g_imA[k][1+j]=args[j];
  u32 pr=args[0]; if(pr && !IsBadReadPtr((void*)(pr+0xA4),12)){ for(int j=0;j<3;j++) g_imPos[k][j]=((float*)(pr+0xA4))[j]; } else { for(int j=0;j<3;j++) g_imPos[k][j]=0; }
  for(int a=0;a<3;a++){ u32 pp=args[2+a]; for(int j=0;j<3;j++) g_imPos[k][3+3*a+j] = (pp && !IsBadReadPtr((void*)pp,12)) ? ((float*)pp)[j] : 0.0f; }
  g_imT[k]=GetTickCount(); g_imN++; }
__attribute__((naked)) void impStub(void){ __asm__ volatile(
  "pushal\n\t" "leal 0x24(%esp),%eax\n\t" "pushl %eax\n\t" "pushl %ecx\n\t" "call _onImpact\n\t" "addl $8,%esp\n\t" "popal\n\t"
  "subl $0x28,%esp\n\t" "pushl %ebx\n\t" "pushl %ebp\n\t" "jmp *_g_retImp\n\t"); }
/* v74: HEALTH-CHANGE RECORDER. 0x4BBF80 = armor component setHealth (Ghidra: [X+0x38] = value, raises [X+0x3C] if exceeded) - every damage
   source ends here. Each DECREASE is recorded (X, old, new, tick); 'hpev <from>' returns them. A death = old > 0 and new <= 0. */
#define HPMAX 256
u32 g_hpX, g_hpNewBits, g_retHp=0x4BBF89; static u32 g_hpN, g_hpEX[HPMAX], g_hpET[HPMAX]; static float g_hpEO[HPMAX], g_hpEN[HPMAX];
void onHp(void){ u32 X=g_hpX; if(!X || IsBadReadPtr((void*)(X+0x38),8)) return; float o=*(float*)(X+0x38), n=*(float*)&g_hpNewBits;
  if(!(n<o)) return; int k=(int)(g_hpN%HPMAX); g_hpEX[k]=X; g_hpEO[k]=o; g_hpEN[k]=n; g_hpET[k]=GetTickCount(); g_hpN++; }
__attribute__((naked)) void hpStub(void){ __asm__ volatile(
  "movl %ecx,_g_hpX\n\t" "movl 4(%esp),%eax\n\t" "movl %eax,_g_hpNewBits\n\t" "pushal\n\t" "call _onHp\n\t" "popal\n\t"
  "pushl %esi\n\t" "movl %ecx,%esi\n\t" "movb 0x12a(%esi),%al\n\t" "jmp *_g_retHp\n\t"); }
static int g_wlock; static u32 g_wlockN; static u8 g_wlockBot[MAXOBJ]; /* v68: wlock 2 = only bots flagged by 'wlockbot <i> <0|1>'
   (team A/B tests, user 14:43: brain team vs native team - the native team must keep its own weapon choice) */ /* v66: wlock 1 = AI infantry may not press MenuSelect1-9 (slots 14-22) unless the brain's ctlx does
   (nativesw 2026-10-27 14:03: after a hand-back the native AI wrote MenuSelect3 via setInput 0x407E95, chain 0x7A57A6>0x74398B>0x7AF6A0,
   and switched an AT bot from the pistol back to the Panzershreck within 0.1 s) */
static int g_xSlot[MAXOBJ][4]; static float g_xVal[MAXOBJ][4]; static u8 g_xN[MAXOBJ]; /* v54: ctlx extra slot overrides */
static u32 g_planT[MAXOBJ];   /* v107k: tick of the row's last plan call */
static u32 g_bCalls[MAXOBJ], g_bSkips[MAXOBJ], g_bSet[MAXOBJ], g_bSetRa[MAXOBJ], g_bSetIdx[MAXOBJ], g_bInf[MAXOBJ]; /* v52 per-bot plan diagnostics (botrep) */
static int extOn(int k){ return k>=0 && g_extUntil[k] && (int)(g_extUntil[k]-GetTickCount())>0; }
static CV g_cv[MAXOBJ]; static u32 g_cvBot; static volatile int g_autoCover=0; /* v58: OFF by default (user 2026-10-26: retire the built-in cover AI - it sent every bot facing one threat the same way and piled them up; Python brain replaces it). F5 / bridge "auto 1" still turn it on. v32 had it on by default. */
static void cvSet(int st,const char *why){ g_cvState=st; g_cvT0=GetTickCount(); puts_("COVER-AI "); hex_(g_cvBot); puts_(" "); puts_(cvName[st]); puts_(" ("); puts_(why); puts_(")"); flush_(); }
static void coverInner(int k); static u32 g_stT[MAXOBJ]; static float g_stX[MAXOBJ], g_stZ[MAXOBJ];
static void coverUpdate(int k){ CV *c=&g_cv[k]; if(!c->side) c->side=1;
  g_cvState=c->st; g_cvSide=c->side; g_cvSwitched=c->sw; g_cvT0=c->t0; g_cvBlockT=c->blockT; g_cvLast=c->last; g_cvThr=c->thr; g_cvLook=c->look;
  g_pfx=c->pfx; g_pfz=c->pfz; g_lastOut=c->lastOut; g_mx0=c->mx0; g_mz0=c->mz0; g_cvBot=g_obj[k];
  coverInner(k);
  c->st=g_cvState; c->side=g_cvSide; c->sw=g_cvSwitched; c->t0=g_cvT0; c->blockT=g_cvBlockT; c->last=g_cvLast; c->thr=g_cvThr; c->look=g_cvLook;
  c->pfx=g_pfx; c->pfz=g_pfz; c->lastOut=g_lastOut; c->mx0=g_mx0; c->mz0=g_mz0; }
/* v34: v33 log - 3 perception-linked bots (infantry perception vt 0x936690) had kind=1 from the timing-based tank mapping.
   Relabel as infantry when the soldier is > 5 m from the tank matrix it was mapped to. UNVERIFIED: soldier position while really in a tank. */
static u8 g_rel[MAXOBJ]; static u32 g_relP[MAXOBJ];   /* v103s: row handed to the native AI by 'release' + its player (seated then) */
static int isInf(int k){ if(g_kind[k]==2) return 1; if(g_kind[k]!=1 || !g_aiSoldier[k]) return 0;
  /* v103s (USER s8t11: 'a few times the ground AI did not seem connected to the brain'; FACT [V code]: 'release' sets the owner matrix to the
     soldier's OWN matrix pointer, so the test below '(u32)s == g_ownerMat' kept a released crewman kind 1 = native AI forever, also on foot after
     he left the plane / landing craft): a released row whose player is no longer seated goes back to brain infantry */
  if(g_rel[k]){ u32 P=g_relP[k]; int seated=P && !IsBadReadPtr((void*)P,0xA0) && *(u32*)P==0x8C44B0u && *(u32*)(P+0x64)!=*(u32*)(P+0x98);
    if(!seated){ g_rel[k]=0; g_kind[k]=2; { int tp0=g_toPkt; g_toPkt=0; puts_("KIND-FIX released bot "); int_(k); puts_(" on foot -> brain"); flush_(); g_toPkt=tp0; } return 1; } return 0; }   /* v103t: log, never into the state packet */
  float *s=soldierMat(g_aiSoldier[k]); if(!s) return 0; float d2=1e9f;
  if(g_ownerMat[k] && !IsBadReadPtr((void*)g_ownerMat[k],64)){ float *tm=(float*)g_ownerMat[k]; float ex=s[12]-tm[12], ez=s[14]-tm[14]; d2=ex*ex+ez*ez; }
  if((u32)s==g_ownerMat[k]) return 0; /* v38: seated in the vehicle */
  { g_kind[k]=2; /* v38: soldier matrix differs from vehicle matrix -> dismounted or wrong timing map */ puts_("KIND-FIX "); hex_(g_obj[k]); puts_(" tank->infantry soldier="); hex_(g_aiSoldier[k]); puts_(" dist^2 to tank matrix="); flt_(d2); flush_(); return 1; }
  return 0; }
/* v83 OWN MODE (user 15:59: the brain must control everything, zero native AI actions). 'own 0|1|2': 1 = every AI infantry bot (kind 2) is
   brain-owned: the native action plan is always skipped (0x78C340 hook, as under ctl) and, with no live ctl, all its input slots read 0;
   2 = also slots the brain does not set are forced to 0 while under ctl (native Lie/Crouch/MenuSelect writes no longer pass through). */
static int g_own; static u32 g_ownZero, g_ownDeny;
static u32 g_lastCmdT; static int brainAlive(void){ return g_lastCmdT && GetTickCount()-g_lastCmdT<5000u; }   /* v103x */
/* v103x (USER 2026-11-05: 'Let's entirely remove handoffs. No more Game AI handoffs - everything is controlled by the brain'): every AI row is
   brain-owned - any kind (infantry, driver, gunner, pilot, passenger), whatever 'own' says (was: own 1/2 and kind 2 infantry only, so seated crews
   ran the native plan + native inputs whenever the brain sent no ctl). No ctl = zero input. */
static int isNative(int k);   /* v104a NATIVE TEAM (USER s8t104: 'the first 15 games allied brain versus axis default game bots. After that, Brain versus Brain'):
   'nativeteam <t>' (0 = none, 1 / 2) - rows of player team t (P+0xAC) are NOT brain-owned: their native plan runs, their AI input writes pass, they
   are not adopted in vehicle seats; the brain sends them nothing (core.send bot gate). Every other row stays brain-owned (v103x). */
/* v105v HANDBACK (server developer, for_burd/2_DETAIL.md question 1: 'the DLL holds every bot until the brain takes it, and does not hand bots back
   to the game's own AI' - frozen bots while a brain loads (8-339 s a map), all round on a map the brain does not play, after a brain crash).
   (a) 'native 1' from the brain (it steps aside: no map data this round, an objective map, an unknown level) - every AI row is the game's own:
       not owned, no plan skip, no spawn refusal, no row-less zeroing; ends with 'native 0' or the next 'ctl' (a brain that drives wants the bots).
   (b) switches.txt 'handback = N' (seconds, 0 = off = v103x as before: USER 2026-11-05 'no more Game AI handoffs'): the bots are the brain's only
       while it DRIVES - a ctl / ctlx / fly / mv / ddrv command within N s; any other command (queries of a loading brain) does not hold them.
       For dedicated servers (their Linux layer hands back 5 s after the last command). The start-up plan skip (v103w) is off with it.
   brainOwns() gates owned(); brainHolds() replaces brainAlive() at every hold (plan skip, PENDSPAWN, row-less input zeroing). */
static int g_handbackMs, g_nativeAll; static u32 g_lastCtlT, g_nativeN;
static int brainOwns(void){ if(g_nativeAll) return 0; if(!g_handbackMs) return 1; return g_lastCtlT && GetTickCount()-g_lastCtlT<(u32)g_handbackMs; }
static int brainHolds(void){ return brainAlive() && brainOwns(); }
static int owned(int k){ return k>=0 && k<g_nobj && g_isAI[k] && !isNative(k) && brainOwns(); }
static void coverInner(int k){ u32 t=GetTickCount(); if(t-g_cvLast<50) return; g_cvLast=t;
  u32 h=(g_thrH[k] && t-g_thrT[k]<15000) ? g_thrH[k] : g_playerHandle;
  float *m=ownerMat(k), *p=h?targetMat(resolveHandle(h)):0; if(!p && h && h==g_playerHandle && g_player) p=soldierMat(g_player);
  int clr=lofClearH(k,h);
  if(!m || !p){ g_cvThr=0; g_cvLook=0; if(g_cvState) cvSet(0,"threat lost"); return; } /* v43: v42 bridge showed 29 bots in cover with 4 threats - state never reset */
  if(g_cvState==0){ g_cvThr=0; g_cvLook=0; if(clr==1){ g_cvSide=1; g_cvSwitched=0; g_mx0=m[12]; g_mz0=m[14]; cvSet(1,"line of fire to threat is clear"); puts_("  threat handle="); hex_(h); puts_(" isPlayer="); int_(h==g_playerHandle); puts_(" dist="); { float qx=p[12]-m[12], qz=p[14]-m[14]; flt_(__builtin_sqrtf(qx*qx+qz*qz)); } flush_(); } return; }
  if(g_cvState==2){ g_cvThr=0; g_cvLook=0; if(t-g_cvT0>5000) cvSet(0,"held cover 5 s"); return; }
  /* MOVE: run perpendicular to the player direction */
  float dx=p[12]-m[12], dz=p[14]-m[14], d=__builtin_sqrtf(dx*dx+dz*dz); if(d<0.1f) d=0.1f; dx/=d; dz/=d;
  float wx=-dz*g_cvSide, wz=dx*g_cvSide, fx=m[8], fz=m[10];
  float cross=fx*wz-fz*wx, dot=fx*wx+fz*wz, err= dot>=0 ? cross : (cross>=0 ? 2.0f-cross : -2.0f-cross); /* monotonic angle proxy, no CRT atan2 */
  float out=err*4.0f; if(out>1)out=1; /* v34: gain 2->4 (user: turns slowly) */ if(out<-1)out=-1; g_cvLook=out*g_lookSign;
  /* v27: learn turn direction from measured rotation (v26 log: guessing flipped repeatedly) */
  if(!g_signKnown && (g_lastOut>0.3f||g_lastOut<-0.3f) && (g_pfx!=0||g_pfz!=0)){ float rot=g_pfx*fz-g_pfz*fx;  /* + = turned toward +cross */
    if(rot>0.02f||rot<-0.02f){ float applied=g_lastOut; g_lookSign = ((rot>0)==(applied*g_lookSign>0)) ? 1.0f : -1.0f;
      /* we want positive err (cross>0) to produce rot>0: lookX = err*k*S where rot sign = sign(lookX)*R; choose S so S*R=+1 */
      { float R = (rot>0)==(applied>0) ? 1.0f : -1.0f; g_lookSign=R; }
      g_signKnown=1; puts_("COVER-AI turn direction learned: lookX sign="); flt_(g_lookSign); flush_(); } }
  g_pfx=fx; g_pfz=fz; g_lastOut=g_cvLook;
  g_cvThr = (err<1.0f && err>-1.0f) ? 1.0f : 0.0f; /* v34: run while within 90 deg (was ~53); user: bots stop to turn */
  /* v34: stuck detection (user: bots run into objects). <0.5 m progress in 1 s while running -> switch side, then give up */
  if(g_cvThr>0){ if(!g_stT[k]){ g_stT[k]=t; g_stX[k]=m[12]; g_stZ[k]=m[14]; }
    else if(t-g_stT[k]>1000){ float sx=m[12]-g_stX[k], sz=m[14]-g_stZ[k]; g_stT[k]=0;
      if(sx*sx+sz*sz<0.25f){ if(!g_cvSwitched){ g_cvSwitched=1; g_cvSide=-g_cvSide; g_cvT0=t; puts_("COVER-AI "); hex_(g_cvBot); puts_(" stuck (moved "); flt_(__builtin_sqrtf(sx*sx+sz*sz)); puts_(" m in 1 s) - switching side"); flush_(); }
        else { cvSet(0,"stuck on both sides"); return; } } } }
  else g_stT[k]=0;
  { float mdx=m[12]-g_mx0, mdz=m[14]-g_mz0; int movedEnough = mdx*mdx+mdz*mdz > 4.0f;
    if(clr==0 && movedEnough){ if(!g_cvBlockT) g_cvBlockT=t; else if(t-g_cvBlockT>500){ g_cvBlockT=0; cvSet(2,"line of fire blocked after moving"); } } else g_cvBlockT=0; }
  if(g_cvState==1 && t-g_cvT0>4000){ if(!g_cvSwitched){ g_cvSwitched=1; g_cvSide=-g_cvSide; g_cvT0=t; puts_("COVER-AI switching side"); flush_(); }
    else cvSet(0,"no cover found in 8 s"); } }
static int selectLook(void){ float *p=g_player?soldierMat(g_player):0; if(!p) return 0;
  float px=p[12], pz=p[14], fx=p[8], fz=p[10]; int best=-1; float bdot=0.97f, bdist=0;
  for(int i=0;i<g_nobj;i++){ if(!g_isAI[i]) continue; float *m=ownerMat(i); if(!m) continue;
    float dx=m[12]-px, dz=m[14]-pz, d=__builtin_sqrtf(dx*dx+dz*dz); if(d<1.0f) continue;
    float dot=(dx*fx+dz*fz)/d; if(dot>0.97f && (best<0 || d<bdist)){ bdot=dot; best=i; bdist=d; } }  /* v28: nearest within ~14 deg */
  { int pb=-1; float pbd=0, pdot=bdot; for(int q=0;q<g_npB;q++){ float *m=soldierMat(g_pSold[q]); if(!m) continue;
      float dx=m[12]-px, dz=m[14]-pz, d=__builtin_sqrtf(dx*dx+dz*dz); if(d<1.0f) continue; float dot=(dx*fx+dz*fz)/d;
      if(dot>0.97f && (best<0 || d<bdist) && (pb<0 || d<pbd)){ pdot=dot; pb=q; pbd=d; } }
    if(pb>=0){ int k=-1; for(int i=0;i<g_nobj;i++) if(g_aiSoldier[i]==g_pSold[pb]) k=i;
      if(k>=0){ best=k; bdist=pbd; bdot=pdot; }
      else { u32 B=g_pB[pb], in = IsBadReadPtr((void*)(B+4),4) ? 0xFFFFFFFF : *(u32*)(B+4);
        puts_("LOOK: perception bot "); hex_(B); puts_(" dist="); flt_(pbd); puts_(" NOT linked: soldier="); hex_(g_pSold[pb]);
        puts_(" perc+4="); hex_(in); puts_(" known="); int_(idxOf(in)); puts_(" readable="); int_(in && in!=0xFFFFFFFF && !IsBadReadPtr((void*)in,0xE8));
        puts_(" isPlayer="); int_(g_pSold[pb]==g_player); flush_(); return -1; } } }
  if(best<0){ puts_("LOOK: no known bot within ~14 deg of where you face"); flush_();
    /* v30: diagnostic only (v29 log: 3x F8 failed with no detail) - list every candidate with distance and cos */
    puts_("  LOOK-DIAG player pos="); flt_(px); puts_(","); flt_(pz); puts_(" fwd="); flt_(fx); puts_(","); flt_(fz); puts_(" nobj="); int_(g_nobj); puts_(" npB="); int_(g_npB); flush_();
    { int nAI=0, noMat=0, shown=0; for(int i=0;i<g_nobj;i++){ if(!g_isAI[i]) continue; nAI++; float *m=ownerMat(i); if(!m){ noMat++; continue; }
        float dx=m[12]-px, dz=m[14]-pz, d=__builtin_sqrtf(dx*dx+dz*dz); if(d<1.0f) d=1.0f; if(shown++>=30) continue;
        puts_("  cand AI "); hex_(g_obj[i]); puts_(g_kind[i]==2?" INF":g_kind[i]==1?" TANK":" ?"); puts_(" sold="); hex_(g_aiSoldier[i]);
        puts_(" dist="); flt_(d); puts_(" cos="); flt_((dx*fx+dz*fz)/d); flush_(); }
      puts_("  AI entries="); int_(nAI); puts_(" without position="); int_(noMat); flush_(); }
    { int noMat=0; for(int q=0;q<g_npB;q++){ float *m=soldierMat(g_pSold[q]); if(!m){ noMat++; continue; }
        float dx=m[12]-px, dz=m[14]-pz, d=__builtin_sqrtf(dx*dx+dz*dz); if(d<1.0f) d=1.0f;
        puts_("  cand PERC "); hex_(g_pB[q]); puts_(" sold="); hex_(g_pSold[q]); puts_(" linked="); int_(isAISoldier(g_pSold[q]));
        puts_(" dist="); flt_(d); puts_(" cos="); flt_((dx*fx+dz*fz)/d); flush_(); }
      puts_("  PERC without position="); int_(noMat); flush_(); }
    return -1; }
  g_cursor=best; g_target=g_obj[best]; g_takeover=0; g_aiWrote[0]=g_aiWrote[1]=0;
  puts_("TARGET (looked at) "); hex_(g_target); puts_(g_kind[best]==1?" TANK":" INFANTRY"); puts_(" dist="); flt_(bdist); puts_(" cos="); flt_(bdot); flush_(); return 1; }
static void dumpTarget(void){
  if(!g_target){ puts_("DUMP: no target (press F8)"); flush_(); return; }
  float *f=(float*)g_target; puts_("DUMP "); hex_(g_target); puts_(" mask@E0="); hex_(*(u32*)(g_target+0xE0)); puts_(" "); hex_(*(u32*)(g_target+0xE4)); flush_();
  for(int i=0;i<NUM_INPUT;i++){ int ai=(g_aiWrote[i>>5]>>(i&31))&1; if(f[i]!=0.0f || ai){
      puts_("  ["); int_(i); puts_("] now="); flt_(f[i]); if(ai){ puts_(" aiLast="); flt_(g_aiLast[i]); } flush_(); } }
}
static void logMat(const char *tag,u32 o){ float *m=soldierMat(o); puts_(tag); if(!m){ hex_(o); puts_(" (no matrix)"); flush_(); return; } hex_(o); puts_(" pos="); flt_(m[12]); puts_(","); flt_(m[13]); puts_(","); flt_(m[14]);
  puts_(" fwd="); flt_(m[8]); puts_(","); flt_(m[9]); puts_(","); flt_(m[10]); flush_(); }
/* v39: own raycast, from disassembly (no log yet proves it):
   0x554CB0 (game's "anything above this point" test) and 0x71A3BB (debug intersection tool) both call
   scene=*(0x97D764); hit(al) = scene->vt[0x48](&hitObj,&hitPos,&normal,&t,&start,&rayVector,&desc)
   desc = {vtable 0x8EB844, mask} (ctor 0x5093C0); accept(obj) = (obj[+4] & mask)==mask (0x5093E0). Ray is relative to start.
   Camera matrix as in 0x71A339: c=[0x97D76C]->vt20()->vt34(); e=c->vt08([0x8DCBC4]); m=e->vt3C(); pos=m+0x30, fwd=m+0x20. */
typedef u8 (__attribute__((thiscall)) *RayFn)(void*,u32*,float*,float*,float*,float*,float*,void*);
static int callable(u32 o,int off){ return o && !IsBadReadPtr((void*)o,4) && inRdata(*(u32*)o) && !IsBadReadPtr((void*)(*(u32*)o+off),4) && inText(*(u32*)(*(u32*)o+off)); }
static float *camMat(void){ u32 c0=*(u32*)0x97D76C; if(!callable(c0,0x20)) return 0; u32 a=((Fn0)*(u32*)(*(u32*)c0+0x20))((void*)c0);
  if(!callable(a,0x34)) return 0; u32 b=((Fn0)*(u32*)(*(u32*)a+0x34))((void*)a); if(!callable(b,0x8)) return 0;
  u32 e=((Fn1)*(u32*)(*(u32*)b+0x8))((void*)b,*(u32*)0x8DCBC4); if(!callable(e,0x3C)) return 0;
  float *m=(float*)((Fn0)*(u32*)(*(u32*)e+0x3C))((void*)e); if(!m || IsBadReadPtr(m,64)) return 0; return m; }
/* v40: v39 log - every ray hit obj 0x190F077C at ~0.1 m, same object at two spots 60 m apart, even straight up: the caster's own body.
   ignore != 0 uses the game's filter subclass 0x8FA3C0 (accept = base accept && obj != [this+8], see 0x554270). */
static int rayCastI(float *start,float *vec,u32 mask,u32 ignore,u32 *obj,float *pos,float *nrm,float *t){
  u32 sc=*(u32*)0x97D764; if(!callable(sc,0x48)) return -1; u32 desc[3]={ignore?0x8FA3C0:0x8EB844,mask,ignore};
  *obj=0; *t=0; for(int i=0;i<3;i++){ pos[i]=0; nrm[i]=0; }
  return ((RayFn)*(u32*)(*(u32*)sc+0x48))((void*)sc,obj,pos,nrm,t,start,vec,desc)&0xFF; }
static int rayCast(float *start,float *vec,u32 mask,u32 *obj,float *pos,float *nrm,float *t){ return rayCastI(start,vec,mask,0,obj,pos,nrm,t); }
/* v41: terrain, from 0x71A3BB-0x71A476 (debug tool): coll=*(0x9A9458); height = coll->vt44(x,z) (float in st0);
   q = coll->vt08(0xB54616FC=[0x9034A4]); hit(al) = q->vt0C(0,&mat4(identity, 0x40D540),&start,&ray,&v40,&hitPos,&o70,&o74,&o38,0).
   Output arg meanings beyond hitPos are UNVERIFIED (buffers zeroed and logged). v40 log: ground at ~90 m not hit by the object query. */
typedef float (__attribute__((thiscall)) *HFn)(void*,float,float);
typedef u8 (__attribute__((thiscall)) *TRay)(void*,u32,float*,float*,float*,float*,float*,u32*,u32*,u32*,u32);
static int terrH(float x,float z,float *h){ u32 c=*(u32*)0x9A9458; if(!callable(c,0x44)) return 0; *h=((HFn)*(u32*)(*(u32*)c+0x44))((void*)c,x,z); return 1; }
static int terrRay(float *st,float *v,float *pos,float *n){ u32 c=*(u32*)0x9A9458; if(!callable(c,0x8)) return -1;
  u32 q=((Fn1)*(u32*)(*(u32*)c+0x8))((void*)c,*(u32*)0x9034A4); if(!callable(q,0xC)) return -2;
  float mat[16]={1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1}; u32 o70[4]={0},o74[4]={0},o38[4]={0};
  for(int i=0;i<3;i++){ pos[i]=0; n[i]=0; }
  return ((TRay)*(u32*)(*(u32*)q+0xC))((void*)q,0,mat,st,v,n,pos,o70,o74,o38,0)&0xFF; }
static void rayLog(const char *tag,float *st,u32 mask,int h,u32 o,float *p,float *n){
  puts_("  "); puts_(tag); puts_(" mask="); hex_(mask); puts_(" hit="); int_(h);
  if(h>0){ float dx=p[0]-st[0],dy=p[1]-st[1],dz=p[2]-st[2]; puts_(" dist="); flt_(__builtin_sqrtf(dx*dx+dy*dy+dz*dz));
    puts_(" pos="); flt_(p[0]); puts_(","); flt_(p[1]); puts_(","); flt_(p[2]); puts_(" nrm="); flt_(n[0]); puts_(","); flt_(n[1]); puts_(","); flt_(n[2]);
    puts_(" obj="); hex_(o); if(o && !IsBadReadPtr((void*)o,8)){ puts_(" vt="); hex_(*(u32*)o); puts_(" flags="); hex_(*(u32*)(o+4)); } }
  flush_(); }
static void rayTest(void){ float *m=camMat(); if(!m){ puts_("RAY: camera matrix not available"); flush_(); return; }
  float st[3]={m[12],m[13],m[14]}, v[3]={m[8]*200.0f,m[9]*200.0f,m[10]*200.0f};
  puts_("RAY camera pos="); flt_(st[0]); puts_(","); flt_(st[1]); puts_(","); flt_(st[2]); puts_(" fwd="); flt_(m[8]); puts_(","); flt_(m[9]); puts_(","); flt_(m[10]); puts_(" len=200"); flush_();
  { float h; if(terrH(st[0],st[2],&h)){ puts_("  TERRAIN height under camera="); flt_(h); puts_(" camera y - height="); flt_(st[1]-h); flush_(); } else { puts_("  TERRAIN height: interface not callable"); flush_(); } }
  { float p[3],n[3]; int h=terrRay(st,v,p,n); puts_("  TERRAIN ray hit="); int_(h);
    if(h>0){ float dx=p[0]-st[0],dy=p[1]-st[1],dz=p[2]-st[2]; puts_(" dist="); flt_(__builtin_sqrtf(dx*dx+dy*dy+dz*dz)); puts_(" pos="); flt_(p[0]); puts_(","); flt_(p[1]); puts_(","); flt_(p[2]);
      puts_(" nrm?="); flt_(n[0]); puts_(","); flt_(n[1]); puts_(","); flt_(n[2]); } flush_(); }
  static const u32 masks[2]={0x2000000,0x2};
  for(int i=0;i<2;i++){ u32 o,o1; float p[3],n[3],t; int h=rayCast(st,v,masks[i],&o1,p,n,&t); rayLog("plain ",st,masks[i],h,o1,p,n);
    if(h>0 && o1){ h=rayCastI(st,v,masks[i],o1,&o,p,n,&t); rayLog("ignore1st",st,masks[i],h,o,p,n);
      if(h>0 && o){ u32 o2=o; h=rayCastI(st,v,masks[i],o2,&o,p,n,&t); rayLog("ignore2nd",st,masks[i],h,o,p,n); } } /* only ignores one object at a time */
    { float s2[3]={st[0]+m[8],st[1]+m[9],st[2]+m[10]}, v2[3]={m[8]*199.0f,m[9]*199.0f,m[10]*199.0f}; h=rayCast(s2,v2,masks[i],&o,p,n,&t); rayLog("offset1m",s2,masks[i],h,o,p,n); } }
  { u32 o1; float p[3],n[3],t; rayCast(st,v,0x2000000,&o1,p,n,&t);
    long long f=0,a=0,b=0; QueryPerformanceFrequency(&f); u32 o; int hits=0; QueryPerformanceCounter(&a);
    for(int i=0;i<1000;i++) hits+=rayCastI(st,v,0x2000000,o1,&o,p,n,&t)>0; QueryPerformanceCounter(&b);
    puts_("  BENCH 1000 rays ignoring 1st object (200 m): us/ray="); flt_(f?((float)(u32)(b-a)*1000000.0f/(float)(u32)f)/1000.0f:-1.0f); puts_(" hits="); int_(hits); flush_(); } }
/* ---- v42 bridge: UDP 127.0.0.1, DLL listens 42420 (commands), sends to 42421 (brain). Game thread only. ---- */
#define WSI __attribute__((dllimport,stdcall))
WSI int WSAStartup(unsigned short,void*); WSI u32 socket(int,int,int); WSI int bind(u32,void*,int);
WSI int sendto(u32,const char*,int,int,void*,int); WSI int recvfrom(u32,char*,int,int,void*,int*); WSI int ioctlsocket(u32,long,u32*); WSI int setsockopt(u32,int,int,const char*,int);   /* v103zo */
typedef struct { short fam; unsigned short port; u32 addr; char z[8]; } SIN;
static u32 g_sock=0xFFFFFFFF; static int g_netState; static SIN g_brain; static u32 g_netSent, g_netCmds;
/* v102k (USER 2026-11-01: 'launch the game and the brain loads automatically'): the bridge opens on the first bot input of a match (netTick runs
   from the setInput hook) -> start the Python brain then, once per game process. BF42AI\autobrain.txt: line 1 = python.exe path (empty = try
   'py -3' then 'python' from PATH), line 2 = run seconds (0 = until the game closes; the brain exits by itself when the state stream stops),
   'off' as the first word = no launch. No file = no launch (the agent's 'brain N' runs keep working). Result logged as AUTOBRAIN lines. */
static char g_dir[260]; static int g_brainTried; static u32 g_brainStartT; static u32 g_rowP[MAXOBJ]; static int deadRow(int k);   /* v103ze: declared early (RESPAWN log) */
static int g_nativeTeam;   /* v104a */
static int isNative(int k){ if(!g_nativeTeam || k<0 || k>=g_nobj || !g_isAI[k]) return 0; u32 P=g_rowP[k];
  if(!P || IsBadReadPtr((void*)P,0xB0) || *(u32*)P!=0x8C44B0u) return 0; return *(int*)(P+0xAC)==g_nativeTeam; }
static u32 g_preSeatPass;   /* v105v: start-up plan actions NOT skipped for a seated row / handback / native */
static int rowSeated(int k){ if(k<0 || k>=g_nobj) return 0; u32 P=g_rowP[k];   /* v105v: the row's player controls an object other than his live body (a seat) */
  if(!P) return g_seatReg[k] ? 1 : 0;   /* review: a row registered from a seat soldier (SEATREG, v105c) has no player yet until the census links it */
  if(IsBadReadPtr((void*)P,0xC8) || *(u32*)P!=0x8C44B0u) return 0; u32 ctl=*(u32*)(P+0x64), body=*(u32*)(P+0x98); return ctl && body && ctl!=body; }
u32 g_preSkip; static u32 g_pSkipU; static u32 g_deadRun;   /* v103zd */ static u32 g_rfStage[5];   /* v103z REGFAIL stage counts */ static u32 g_rcN, g_rcUs, g_rcMaxUs, g_rcMaxN, g_cdMaxUs, g_cdMaxN; static int g_nplanSet;   /* v103w: native plan actions skipped before the brain's 'nplan' (its plan-skip setting) arrives */   /* v103w: tick of a successful autobrain launch */
static int brainTry(const char *cmd){ char cl[800]; int k=0; while(cmd[k] && k<799){ cl[k]=cmd[k]; k++; } cl[k]=0;
  u32 si[17]; for(int j=0;j<17;j++) si[j]=0; si[0]=68; u32 pi[4]={0,0,0,0};
  /* v102x (USER 2026-11-02: seamless on every mod): the game's own command line ('+game <mod>' after a mod switch) for the brain - the child
     inherits this process's environment (brainlib/level.py reads BF42_GAMECMD) */
  { char *gc=GetCommandLineA(); if(gc) SetEnvironmentVariableA("BF42_GAMECMD", gc); }
  BOOL ok=CreateProcessA(0,cl,0,0,0,0x08000000u /* CREATE_NO_WINDOW */,0,g_dir,si,pi);
  puts_("AUTOBRAIN: "); puts_(ok?"started pid ":"failed ("); if(ok) int_((int)pi[2]); else { int_((int)GetLastError()); puts_(")"); } puts_(" <- "); puts_(cl); flush_();
  if(ok){ CloseHandle((HANDLE)pi[0]); CloseHandle((HANDLE)pi[1]); g_brainStartT=GetTickCount(); if(!g_brainStartT) g_brainStartT=1; } return ok; }
/* v103zw ONE SWITCH FILE (USER 2026-11-08: combine the one-line switch files into one annotated file): BF42AI\switches.txt, 'name = value'
   per line, '#' = comment (whole line or after the value). swGet(key) -> the value (trimmed) and 1, or 0 when the file / key is missing (callers
   then read their old single file). Keys the DLL reads: hotkeys, autobrain (0 = no launch), autobrain_python, autobrain_seconds, keyfocus, humanrows,
   seatkeep, handback, seatswap, hearfix.
   v105x s8t378 SWREAD (server developer follow-up NOTE.md point 2): the old swGet read ONE 32 KB block, the file is 116 KB -> humanrows / seatkeep / handback /
   hearfix (55-109 KB in) were never seen (the defaults happened to match here; a server's 'handback = 5' was silently ignored). Now the whole file is
   read in 32 KB chunks, whole lines only (a partial last line moves to the front for the next read; a line longer than the buffer is skipped). */
static int swGet(const char *key, char *out, int mx){
  char fn[300]; int n=0; while(g_dir[n] && n<250){ fn[n]=g_dir[n]; n++; } const char *nm="switches.txt"; for(int i=0;nm[i];i++) fn[n++]=nm[i]; fn[n]=0;
  HANDLE h=CreateFileA(fn,0x80000000u,1,0,3,0x80,0); if(h==(HANDLE)-1) return 0;
  static char b[32768]; int have=0, first=1, skip=0;
  for(;;){
    u32 rd=0; if(!ReadFile(h,b+have,(u32)(sizeof(b)-1-have),&rd,0)) rd=0;
    int eof=(rd==0); have+=(int)rd; b[have]=0;
    int i=0; if(first){ first=0; if(have>=3 && (u8)b[0]==0xEF && (u8)b[1]==0xBB && (u8)b[2]==0xBF) i=3; }   /* UTF-8 BOM */
    while(i<have){ int ls=i; while(i<have && b[i]!='\n') i++;
      if(i>=have && !eof){ i=ls; break; }   /* partial line: keep it for the next read */
      int le=i; if(i<have) i++;
      if(skip){ skip=0; continue; }   /* the tail of a line longer than the buffer */
      int p=ls; while(p<le && (b[p]==' '||b[p]=='\t')) p++;
      if(p>=le || b[p]=='#') continue;
      int k=0; while(key[k] && p+k<le){ char c=b[p+k]; if(c>='A' && c<='Z') c=(char)(c+32); if(c!=key[k]) break; k++; }
      if(key[k]) continue;
      int q=p+k; while(q<le && (b[q]==' '||b[q]=='\t')) q++;
      if(q>=le || b[q]!='=') continue;
      q++; while(q<le && (b[q]==' '||b[q]=='\t')) q++;
      int e=q; while(e<le && b[e]!='#' && b[e]!='\r') e++;
      while(e>q && (b[e-1]==' '||b[e-1]=='\t')) e--;
      int m=0; while(q<e && m<mx-1) out[m++]=b[q++]; out[m]=0; CloseHandle(h); return 1; }
    if(eof) break;
    int r=have-i; if(r>=(int)sizeof(b)-1){ r=0; skip=1; }   /* one line fills the whole buffer: drop it */
    for(int j=0;j<r;j++) b[j]=b[i+j]; have=r; }
  CloseHandle(h); return 0; }
static void launchBrain(void){ if(g_brainTried) return; g_brainTried=1;
  char py[300]; char sec[16]; int a=0, c=0;
  if(swGet("autobrain_python",py,300)){   /* v103zw: switches.txt */
    char ab[16]; if(swGet("autobrain",ab,16) && ab[0]=='0'){ puts_("AUTOBRAIN: switches.txt autobrain = 0 - brain not launched"); flush_(); return; }
    char s2[16]; if(swGet("autobrain_seconds",s2,16)) for(int j=0; s2[j]>='0' && s2[j]<='9' && c<15; j++) sec[c++]=s2[j];
    sec[c]=0; if(!c){ sec[0]='0'; sec[1]=0; }
    a=0; while(py[a]) a++; while(a && py[a-1]==' ') py[--a]=0; }
  else {
  char fn[300]; int n=0; while(g_dir[n] && n<250){ fn[n]=g_dir[n]; n++; } const char *nm="autobrain.txt"; for(int i=0;nm[i];i++) fn[n++]=nm[i]; fn[n]=0;
  HANDLE h=CreateFileA(fn,0x80000000u,1,0,3,0x80,0); if(h==(HANDLE)-1){ puts_("AUTOBRAIN: no switches.txt autobrain_python / autobrain.txt - brain not launched"); flush_(); return; }
  char b[600]; u32 rd=0; ReadFile(h,b,599,&rd,0); CloseHandle(h); b[rd]=0;
  int i=0; while(b[i] && b[i]!='\r' && b[i]!='\n' && a<299){ py[a++]=b[i++]; } py[a]=0;
  while(a && py[a-1]==' ') py[--a]=0;
  while(b[i]=='\r'||b[i]=='\n') i++;
  while(b[i]>='0' && b[i]<='9' && c<15){ sec[c++]=b[i++]; } sec[c]=0; if(!c){ sec[0]='0'; sec[1]=0; } }
  if(py[0]=='o'&&py[1]=='f'&&py[2]=='f'){ puts_("AUTOBRAIN: autobrain python says off"); flush_(); return; }
  char cmd[800]; const char *tails[4]; char t1[600];
  { int m=0; const char *q=" -u \""; for(int j=0;q[j];j++) t1[m++]=q[j]; for(int j=0;g_dir[j]&&m<500;j++) t1[m++]=g_dir[j];
    const char *e="bf42brain.py\" "; for(int j=0;e[j];j++) t1[m++]=e[j]; for(int j=0;sec[j];j++) t1[m++]=sec[j]; t1[m]=0; }
  /* v106r PYBUNDLE (s8t448, USER 2026-12-15 'Yes, bundle it' after a player asked for a built-in Python): the release ships Python's official
     embeddable package in BF42AI\python (tools/pybundle.py: 3.14.11, the version pylib's numpy / scipy are built for). Order: the switch's /
     autobrain.txt's python.exe, then BF42AI\python\python.exe when the file is there, then 'py -3', then 'python' from PATH. FACT [V s8t448]:
     the embedded Python leaves the script's folder off sys.path; its sitecustomize.py puts it back (bf42brain.py, tools, secondcore). */
  char bp[300]; int bundled=0;
  { int m=0; for(int j=0;g_dir[j]&&m<270;j++) bp[m++]=g_dir[j]; const char *e="python\\python.exe"; for(int j=0;e[j];j++) bp[m++]=e[j]; bp[m]=0;
    HANDLE hb=CreateFileA(bp,0x80000000u,1,0,3,0x80,0); if(hb!=(HANDLE)-1){ CloseHandle(hb); bundled=1; } }
  tails[0]=py; tails[1]=bp; tails[2]="py -3"; tails[3]="python";
  for(int v=0; v<4; v++){ if(v==0 && !py[0]) continue; if(v==1 && !bundled) continue; int m=0;
    if(v<2){ cmd[m++]='"'; for(int j=0;tails[v][j]&&m<300;j++) cmd[m++]=tails[v][j]; cmd[m++]='"'; } else for(int j=0;tails[v][j];j++) cmd[m++]=tails[v][j];
    for(int j=0;t1[j]&&m<790;j++) cmd[m++]=t1[j]; cmd[m]=0;
    if(brainTry(cmd)) return; } }
/* v104f BRIDGE AFTER A ROUND CHANGE (USER 2026-11-13: after Market Garden's first round ended 'a new one just began' - FACTS [V]: BF42AI.log
   was rewritten (every 'installed' line again = the game restarted its process, command line '+restart 1'), 'BRIDGE: bind 42420 failed', no
   AUTOBRAIN line, autobrain.log: the brain stopped 13:09:50 'no state packets' and was never started again; the same was noted before
   (REFERENCE 'MATCH RESET breaks the bridge', cause [U]). netInit gave up for the whole process after one failed bind, and launchBrain only
   runs once the bridge listens. NOW [D]: (1) port 42420 taken -> the bridge binds the first free port of 42430..42437 and goes on; the brain
   sends its commands to the port the state packets come FROM (brainlib/core.py), so the number does not matter; (2) the socket is marked not
   inheritable (SetHandleInformation), in case the restarted game inherits the old process's handles and that is what keeps 42420 bound [U]. */
static int g_port;
static void netInit(void){ static char wsa[512]; g_netState=-1;
  if(WSAStartup(0x0202,wsa)!=0){ puts_("BRIDGE: WSAStartup failed"); flush_(); return; }
  u32 sk=socket(2,2,17); if(sk==0xFFFFFFFF){ puts_("BRIDGE: socket failed"); flush_(); return; }
  SetHandleInformation((HANDLE)sk,1 /* HANDLE_FLAG_INHERIT */,0);
  { int port=0;
    for(int k=0;k<9 && !port;k++){ int pt = k ? 42429+k : 42420; SIN me={2,(unsigned short)((pt>>8)|((pt&255)<<8)),0x0100007F,{0}};
      if(bind(sk,&me,16)==0) port=pt; else { puts_("BRIDGE: bind "); int_(pt); puts_(" failed"); flush_(); } }
    if(!port){ puts_("BRIDGE: no free port (42420, 42430-42437) - no brain this session"); flush_(); return; }
    g_port=port; }
  u32 nb=1; ioctlsocket(sk,(long)0x8004667E,&nb); /* FIONBIO */
  { int rb=1<<20; setsockopt(sk,0xFFFF,0x1002,(const char*)&rb,4); }   /* v103zo: SO_RCVBUF 1 MB - commands deferred by the per-frame budget wait in the socket */
  g_brain.fam=2; g_brain.port=(unsigned short)((42421>>8)|((42421&255)<<8)); g_brain.addr=0x0100007F;
  g_sock=sk; g_netState=1; puts_("BRIDGE: listening 127.0.0.1:"); int_(g_port); puts_(", sending state to :42421"); flush_(); launchBrain(); }
static float parseF(const char **pp){ const char *p=*pp; while(*p==' ') p++; int neg=0; if(*p=='-'){ neg=1; p++; }
  float v=0; while(*p>='0'&&*p<='9'){ v=v*10+(float)(*p-'0'); p++; } if(*p=='.'){ p++; float f=0.1f; while(*p>='0'&&*p<='9'){ v+=f*(float)(*p-'0'); f*=0.1f; p++; } }
  *pp=p; return neg?-v:v; }
static int startsWith(const char *a,const char *b){ while(*b) if(*a++!=*b++) return 0; return 1; }
/* v106m CMDBATCH (s8t436; USER 2026-12-13: 'when a lot of bots converge on an area and engage in combat, the frames tend to drop ... any ways to optimize the
   code'). FACTS [V BF42AI.log of that round, 159 DLLCOST lines against the replay's shots]: the mod takes 345 ms of the game's 10 s in the quietest quarter and
   359 ms in the busiest one (36 against 346 shots per 10 s) - its share does not grow with the fighting; ~2500 commands a second came as one datagram each
   (a recvfrom per command, a sendto per reply = about half of those 350 ms). NOW: a datagram may hold many commands, one per line; after the brain's
   'cmdbatch 1' the replies of one batch share datagrams too, separated by the byte 1 (state packets stay alone). */
static char g_rb[16000]; static int g_rbn, g_inBatch, g_repBatch;
static void rbFlush(void){ if(g_rbn>0 && g_sock!=0xFFFFFFFF) sendto(g_sock,g_rb,g_rbn,0,&g_brain,16); g_rbn=0; }
static void pktBegin(void){ g_plen=0; g_toPkt=1; }
static void pktEnd(void){ g_toPkt=0; if(g_sock==0xFFFFFFFF || !g_plen) return; g_netSent++;
  if(g_repBatch && g_inBatch && g_plen<6000){ if(g_rbn+g_plen+1>15900) rbFlush(); if(g_rbn) g_rb[g_rbn++]=1; for(int i=0;i<g_plen;i++) g_rb[g_rbn++]=g_pkt[i]; return; }
  rbFlush(); sendto(g_sock,g_pkt,g_plen,0,&g_brain,16); }
/* ray with caster-body rule (v41 log: first hit at ~0.1 m is the caster's own body) + terrain; returns 0 none, 1 object, 2 terrain */
/* v46: v45 log - every soldier holds its body (vt 0x8EB128) at soldier+0x3C (other hits were neighbours, objects are 0x58 apart). */
typedef void (__attribute__((thiscall)) *EvFn)(void*,int,u32); static u32 g_selN; /* v81 */
/* v81: replica of exe 0x613440 (thiscall, ecx = body+0x2C0): index [a+0x20] (< 0 -> 0) into table [[0x9C9664]+0x18 .. +0x1C), entry +0x2C = flags.
   Template [body+0x4C] +0x344/+0x348/+0x34C = ids of Lb_SitInVehicle / Ub_SitInVehicle / Lb_StandInVehicle (exe 0x4F62DF-0x4F6366); 0x4FCA3F/0x4FCA60
   pass +0x34C / +0x344 to 0x613480 on body+0x2C0 (UNVERIFIED that the id equals the index at +0x20 - compare with a seated driver). */
static u32 animFlags(u32 body,int *ix){ u32 a=body+0x2C0; *ix=-1; if(IsBadReadPtr((void*)(a+0x20),4)) return 0xFFFFFFFFu; int i=*(int*)(a+0x20); *ix=i; if(i<0) return 0;
  if(IsBadReadPtr((void*)0x9C9664,4)) return 0xFFFFFFFFu; u32 g=*(u32*)0x9C9664; if(!g||IsBadReadPtr((void*)(g+0x18),8)) return 0xFFFFFFFFu;
  u32 b=*(u32*)(g+0x18), e=*(u32*)(g+0x1C); if(!b || (u32)i>=(e-b)/4) return 0; u32 q=*(u32*)(b+4*(u32)i); if(!q||IsBadReadPtr((void*)(q+0x2C),4)) return 0; return *(u32*)(q+0x2C); }
static u32 bodyOf(u32 so){ if(!so || IsBadReadPtr((void*)(so+0x3C),4)) return 0; u32 b=*(u32*)(so+0x3C); return (b && !IsBadReadPtr((void*)b,4) && *(u32*)b==0x8EB128) ? b : 0; }
/* v99b (t98e/vp3: a bot in a stationary MG sits in the PCO's DRIVER seat; then [soldier+0x3C] = the PCO (vt 0x8F8670), bodyOf() = 0, the B row
   lost the body, field 25 read 0 and g_bseat was cleared at once - the kind-1 relabel then went through). Keep the body remembered at 'use'. */
static u32 botBody(int i){ u32 b=bodyOf(g_aiSoldier[i]); if(!b && i>=0 && i<MAXOBJ && g_bseat[i] && g_bseatBody[i] && !IsBadReadPtr((void*)g_bseatBody[i],0x420) && *(u32*)g_bseatBody[i]==0x8EB128) b=g_bseatBody[i]; return b; }
/* v104k VERTICAL RAYS (USER 2026-11-15 Guadalcanal: stutter; then 'we optimize in other ways to both retain performance and bot capability').
   FACTS [V bf42brain.log RAYCOST, one 11.4 min round, per caller]: every caller whose rays are exactly vertical is dear - nav3d scan
   (0,-D,0) 616 us per ray (15173 rays, 9.3 s), strip survey down rays 748 us, the brain's two blocking down rays 400 us - and every caller
   with slanted rays is cheap whatever the length: sight lines 296 m 14 us, vehicle sight 349 m 13 us, cover / fight probes 112-130 m 4-5 us,
   survey's level probes 1 us. A ray here = the object cast + the terrain cast (terrRay); WHICH of the two is slow for a vertical ray is
   not known [U] - both are timed now (uo= / ut= in the reply, DLLCOST 'ray obj / terr / vertical'). NOW [D]: for an exactly vertical ray
   the terrain part is taken from the terrain height function (terrH, the game's own, one value per x,z): down ray from above the ground ->
   the hit is the ground point when it lies inside the ray, normal from the height differences 0.5 m around it; up ray from above the
   ground -> no terrain hit; a start below the ground -> the game's terrRay as before. SELF-CHECK: the first VCHK_N vertical rays of a
   session are cast both ways; more than VCHK_BAD of them differing (hit / no hit, or > 0.15 m) turns the short cut off for the session
   (VERTCHK line either way). */
#define STRAFE_FIRE_M 350.0f
#define STRAFE_BREAK_M 90.0f
#define STRAFE_LINE_DEG 5.0f    /* v106l (rules at flyLead) [D] */
#define STRAFE_STEEP_DEG 14.0f
#define STRAFE_EXT_M 190.0f
#define STRAFE_OUT_M 320.0f
/* v106s LOWRUN (s8t464, USER 2026-12-18 'in FH the fighters never strafe'). FACTS [V logs\BF42AI_20261217-18 Tarawa rounds + brain AIRTEST]: FH
   Zeros started 105 strafes, 12 runs began, 49 times 'strafe: no line, out and round again'; 27 of the 49 at 20-49 m over the ground (base-game run
   starts: 50-370 m). The start needs dh < dst = hT / tan(slope) AND dh > STRAFE_EXT_M: below 190 x tan 12 deg = 40 m over the target the window is
   EMPTY (bot45 18:22:10 lined up 3 deg at 318 m, 40 m high -> round again). The one run that began did so in a 113 deg pull turn, swung 24 deg off
   and broke off 1.8 s later, 0 rounds. RULES [D]: (a) a lined-up plane that is low starts a SHALLOW run straight away when the run keeps at least
   STRAFE_LOW_RUN_M of gun range (inside STRAFE_FIRE_M) before its break-off point on the line to the target (break-off height rel = p1) and it is
   STRAFE_LOW_UP_M above rel; (b) no run starts with more than STRAFE_START_BANK of bank. Switch lowrun (default 1; 0 = v106r). */
#define STRAFE_LOW_RUN_M 100.0f
#define STRAFE_LOW_UP_M 8.0f
#define STRAFE_START_BANK 60.0f
static int g_lowRun=1; static u32 g_lowRunN;
/* v106t LOWBANK + PULLSAFE (s8t465; USER 2026-12-18: 'planes were crashing into trees/the ground/buildings whilst trying to strafe'). FACTS [V replay
   20261218-230324 + DLL FLY lines, FH Tarawa]: 5 Zeros died at full health (sudden hp 100 -> 0 = a crash): bot4 rolled to bank -126 in the strafe
   approach (phase 0) 64 m over the ground, nose fell to -33 deg, 32 m/s sink, into the ground; bot24 bank -109 at its break-off 40 m up, 28 m/s
   sink, into the ground; bot33 (pursuit, mode 3) bank -101 at 43 m, then clipped a palm top climbing out; bot11 banked 80 deg in its run, broke
   off 19 m up sinking 21 m/s, into the ground; bot10 banked 67 in its run, broke off at 33 m sinking 21 m/s, bottomed out 7 m up in a palm grove.
   The NOSE law (v106l, modes 3 / 5 phases 0-1) banks up to 110 deg when the aim is below the nose and off to the side (a split-S); its ground guard
   looks 1.5-2.5 s ahead - an inverted plane first needs ~1.5-2 s to roll back (Zero roll p90 60 deg/s [V replay]). The run's break-off height
   took the pull-out loss as (v / 0.7 rad/s)(1 - cos gam) = 6-9 m; 8 measured pull-outs (phase 2 to 'pulled out') lost 0.57-0.9 s x the sink rate
   at the break-off with the wings within 62 deg of level (4-22 m), 1.23 s at bank 66 (bot10), 1.42+ s inverted (bot24). RULES [D]: (a) LOWBANK - below LOWBANK_H over the ground (or the ground ahead) the NOSE law banks no more than
   LOWBANK_DEG (LOWBANK_RUN_DEG in the gun run) and does not pull while the bank is past 90 deg (it rolls first); (b) PULLSAFE - the run's
   pull-out loss is at least PULL_T_S x the sink rate (+ the roll-out past PULL_BANK_DEG at PULL_ROLL_DS), and phase 2 does not pull while the
   bank is past 90 deg. Switches lowbank / pullsafe (1; 0 = as v106s). */
#define LOWBANK_H 150.0f
#define LOWBANK_DEG 60.0f
#define LOWBANK_RUN_DEG 45.0f
#define PULL_T_S 1.0f
#define PULL_BANK_DEG 45.0f
#define PULL_ROLL_DS 60.0f
static int g_lowBank=1, g_pullSafe=1; static u32 g_lowBankN, g_lowBankInvN, g_pullSafeN, g_pullInvN, g_pullDiveN;
/* v106x PULLSAFE (c) (s8t490): bombing dives (mode 4) too. FACTS [V soak rounds 2026-12-21 + the user's 00:59 round, FH Alpenfestung]: 5 of 8 B-26 lost within 1 s of 'AIRSALVO ... dropped 4 bombs at 19-25 m', path -13..-24 deg, sinking
   12-24 m/s, last height 3-10 m: the release floor took the pull-out loss as (v / 0.7)(1 - cos gam) = 7 m; 62 measured pull-outs from bomb runs lost 0.61 x the sink rate (p90 0.71, steep dives 0.93). RULE: at least PULL_T_S x the sink rate
   there as well; the drop itself stays as it was (CCIP, else the whole load at the floor). Same switch pullsafe */
/* v106y PULLAHEAD (s8t490). FACTS [V server FH Alpenfestung 2026-12-21 05:35, 8 bomb runs in the FLY lines]: 6 pulled out 14-32 m up, 2 at 6-7 m and both planes were lost there. bot51 05:41:42 released 57 m up at -18 deg, 69 m/s, held the dive for
   the 0.9 s stick and lost 38 m in all - and the ground behind the target is 12 m higher (it is 12-16 m higher in 4 of the 8 runs): the floor looked only at the ground under the plane. bot51 05:45:27 released 32 m up while the nose still went down
   at 14 deg/s: the pull-out lost 24 m where 1 s of sink = 17 m. RULES: (a) the late floor, the end of the stick and a gun run's break-off count from the highest ground 1 (gun runs) / 1-2 s ahead; (b) a nose still pitching down adds up to
   PA_Q_MAX_S of sink; (c) a release from which the stick would hold the dive below that floor pulls up at once while the bombs fall (as LOWPULL_M). Switch pullahead (1; 0 = as v106x) */
#define PA_Q_DS 35.0f
#define PA_Q_MAX_S 0.5f
static int g_pullAhead=1; static u32 g_pullAheadN;
static float pitchLoss(float vy, float q){ float sk=vy<0.0f?-vy:0.0f, t=q<0.0f?-q/PA_Q_DS:0.0f; return sk*(t>PA_Q_MAX_S?PA_Q_MAX_S:t); }
static float roomAhead(const float *P, float vx, float vz, float h, int n){ int k_; float r=h; for(k_=1;k_<=n;k_++){ float t2=-1e9f; terrH(P[0]+vx*(float)k_, P[2]+vz*(float)k_, &t2); if(P[1]-t2<r) r=P[1]-t2; } return r; }
static float pullLoss(float vy, float bank){ float sk=vy<0.0f?-vy:0.0f, ab=bank<0.0f?-bank:bank; return sk*PULL_T_S+(ab>PULL_BANK_DEG?(ab-PULL_BANK_DEG)/PULL_ROLL_DS*sk:0.0f); }
/* v107a PULLCURVE (s8t491). FACTS [V 58 pull-outs in the FLY lines of the server rounds of 2026-12-21, B-26 / Go-229 / Ar 234 / P-47D / Cub]: 1 s of sink is right for shallow runs only. r18 bot18 (B-26) pulled up 78 m over the ground at -40 deg, 73 m/s,
   the nose still going down 14 deg/s: it needs ~90 m; three gun runs at -35..-41 deg hit the ground the same way. The old height was up to 34 m short and more than its 12 m margin short in 7 of 58. What the path does is lift: it
   turns up at k v - g cos(path) / v (rad/s), so a slow plane pulls out slower. k = lift / mass / v^2 with full elevator: 0.0064 fits B-26, Go-229 and Ar 234, 0.0101-0.0112 the P-47D; the turn rates the bots learned by themselves
   (turn_learned.json) give the same numbers. RULE: height lost = v / rate (1 - cos a) + PC_LAG_S of sink, a = path angle + PC_LAG_S x the rate the nose still goes down; at most 2 m short in all 58, 9 m to spare in the median.
   k is kept per plane type (vehicle template), starts at PC_K and learns from every pull-out entered with the wings near level: the k that explains the height lost (pcSolve; one that ends in the ground counts for the part flown - the
   four of 2026-12-21 give 0.0061-0.0071). A lower one is taken over at once (x PC_DOWN), a higher one only from steep (PC_STEEP deg) and fast runs (PC_FAST m/s: slow B-26 pull-outs read 82-90, fast steep ones 68), x PC_SAFE, half way. Turns are no source: below 58 m/s every plane turns with
   0.009-0.016 and does not pull out with it (first server round of v107a: Go-229 0.0087). Bomb dives and gun runs. Switch pullcurve (1; 0 = as v106z) */
#define PC_K 0.0064f
#define PC_KMIN 0.0035f
#define PC_KMAX 0.0115f
#define PC_LAG_S 0.55f
#define PC_WMIN 0.10f
#define PC_BANK 25.0f
#define PC_STEEP 28.0f
#define PC_FAST 58.0f
#define PC_LEAST 14.0f
#define PC_DOWN 0.8f
#define PC_UP 0.5f
#define PC_SAFE 0.85f
#define PC_ROWS 24
static int g_pullCurve=1; static u32 g_pullCurveN; static struct { u32 tpl; float k; } g_pcK[PC_ROWS];
static u32 pcTpl(u32 root){ return (root && !IsBadReadPtr((void*)(root+0x4C),4)) ? *(u32*)(root+0x4C) : 0; }
static float pcK(u32 tpl){ int j; for(j=0;j<PC_ROWS;j++) if(tpl && g_pcK[j].tpl==tpl) return g_pcK[j].k; return PC_K; }
static float pcStep(float k, float o, float a, float spd){ if(o<k) return k+PC_DOWN*(o-k); o*=PC_SAFE; return (a>=PC_STEEP && spd>=PC_FAST && o>k) ? k+PC_UP*(o-k) : k; }
static void pcSet(u32 tpl, float k){ int j; for(j=0;j<PC_ROWS;j++) if(g_pcK[j].tpl==tpl || !g_pcK[j].tpl){ g_pcK[j].tpl=tpl; g_pcK[j].k=k; return; } }
/* v105y CCIP (s8t381, USER BoB test 23:25: 'every bomber dive and then bomb missed'). FACTS [V replay_20261208-232452, 10 Ju88 dives = 20 bombs]: every
   release came 7-30 m PAST the target, path -55..-58 deg at 81-90 m/s, 170-200 m up -> predicted impacts 104-130 m beyond it (one 211-235 m; splash radius
   30 m). The track (dive at 417.7 s): level at 345 m over the target until it lay 215 m ahead (line of sight -58 deg); the pitch-over took 3 s (-5 -> -58
   deg, ~20 deg/s) while the plane flew ~180 m on, so the line of sight went to -88 deg - the plane never got onto its dive line, and phase 1 released at
   relH whatever the aim. RULES [D], only when the brain sends the bomb gravity (fly arg 16 > 0, brain switch ccip):
   (1) the dive starts early by the pitch-over arc: radius R = speed / DIVE_PITCH_RAD, start when the target is closer than R sin(dive) + (height over it
       - R (1 - cos dive)) / tan(dive) (was height / tan(dive));
   (2) CCIP release: each tick the bomb's impact point is solved (plane velocity, gravity g from the brain, target height arg 15); the release starts when
       that point reaches the target less half the stick (bombs 0.25 s apart at the racks' rof 4) and lies within CCIP_CROSS_M across, and the button is
       held for the stick (arg 17 bombs) - only after the point was seen SHORT of the target with the plane in its dive (path >= 75 % of the dive
       angle; a level plane's impact point lies far beyond - offline sim: an unarmed release fired at the dive start, 50-150 m long); an impact point already more than CCIP_ABORT_M away when the plane reaches relH = no release, pull out ('ccip
       abort' - the brain flies the attack again). */
#define DIVE_PITCH_RAD 0.30f
#define CCIP_CROSS_M 25.0f
#define CCIP_ABORT_M 45.0f   /* v106e (s8t415 AGGRO, USER: 'be okay with their bombs falling slightly off target (instead of holding and waiting for another pass)'): was 20 - at the floor a Ju88 6-bomb stick (40-95 m long [V replay 223245]) still hits with its impact point 45 m out; beyond that the abort / salvo as before */
/* v106c (s8t386, USER BoB test 00:55: 'They just crash into their targets a little much'. FACT [V BF42AI log + bf42brain.log]: 12 bombers died 6-12 m
   over the ground at ~70 m/s right over the towers - low runs released 80 m out 24-28 m over the target, held the dive through the 3-bomb stick
   (0.62 s, 'stick done' 40 m out 17-20 m up, -11 deg) and crossed the tower at ~11 m still descending; the USER pulls up while his stick falls):
   a CCIP release under LOWPULL_M over the target pulls out at once (phase 2) while the stick keeps falling (the button is held relMs). */
#define LOWPULL_M 45.0f
/* v106a (s8t384, USER BoB test 00:23: Ju88s missed / too slow; FACT [V BF42AI log FLY 33]: straight in on Clacton at 249 m out 95 m over the target -
   no dive start: hT was measured from the AIM point the brain raises by the bomb's drop (30-60 m), so 95 m counted as ~45 < rel + 30, and phase 0
   climbed toward that raised point + ah -> over the target at 141 m, level): with the CCIP args the dive's heights (start test, approach, climb-away,
   the relH fallback) are over the real target height (arg 15); the aim of the dive itself stays raised. */   /* v105z (s8t382): was 45 - a fallback stick 41-46 m long hit nothing [V replay 235534 t 206] */
#define VCHK_N 300
#define VCHK_BAD 15
static u32 g_brObjUs, g_brTerUs, g_dcObjUs, g_dcTerUs, g_dcVertN, g_dcVertUs, g_vchkN, g_vchkBad, g_vchkDone; static int g_vertShort=1; static float g_vchkMax;
static u32 dcUs(long long a, long long b);
static int terrVert(float *st,float *v,float *tp,float *tn){   /* -> 1 hit, 0 none, -1 not applicable (use terrRay) */
  float h; if(!terrH(st[0],st[2],&h)) return -1;
  if(st[1]<h) return -1;                      /* start below the ground: the game's own answer */
  if(v[1]>0) return 0;                        /* above the ground, going up */
  if(st[1]+v[1]>h) return 0;                  /* ends above the ground */
  tp[0]=st[0]; tp[1]=h; tp[2]=st[2];
  { float a=h,b=h,c=h,d=h; terrH(st[0]+0.5f,st[2],&a); terrH(st[0]-0.5f,st[2],&b); terrH(st[0],st[2]+0.5f,&c); terrH(st[0],st[2]-0.5f,&d);
    float nx=-(a-b), nz=-(c-d), l=__builtin_sqrtf(nx*nx+1.0f+nz*nz); tn[0]=nx/l; tn[1]=1.0f/l; tn[2]=nz/l; }
  return 1; }
static int bestRay(float *st,float *v,float *pos,float *nrm,float *dist,u32 *obj,u32 ign){ u32 o; float p[3],n[3],t; int kind=0; *dist=0; *obj=0;
  long long q0,q1,q2; QueryPerformanceCounter(&q0);
  int h=ign ? rayCastI(st,v,0x2000000,ign,&o,p,n,&t) : rayCast(st,v,0x2000000,&o,p,n,&t);
  if(h>0){ float dx=p[0]-st[0],dy=p[1]-st[1],dz=p[2]-st[2]; if(dx*dx+dy*dy+dz*dz<0.09f && o){ u32 ig=o; h=rayCastI(st,v,0x2000000,ig,&o,p,n,&t); } }
  if(h>0){ float dx=p[0]-st[0],dy=p[1]-st[1],dz=p[2]-st[2]; *dist=__builtin_sqrtf(dx*dx+dy*dy+dz*dz); kind=1; *obj=o; for(int i=0;i<3;i++){ pos[i]=p[i]; nrm[i]=n[i]; } }
  QueryPerformanceCounter(&q1);
  { float tp[3]={0},tn[3]={0}; int th_;
    int vert = v[0]>-1e-4f && v[0]<1e-4f && v[2]>-1e-4f && v[2]<1e-4f && (v[1]>1e-3f || v[1]<-1e-3f);
    if(vert && g_vertShort){ th_=terrVert(st,v,tp,tn);
      if(th_<0) th_=terrRay(st,v,tp,tn);
      else if(!g_vchkDone){ float gp[3],gn[3]; int g_=terrRay(st,v,gp,gn)>0; float d_= (g_ && th_>0) ? (gp[1]>tp[1]?gp[1]-tp[1]:tp[1]-gp[1]) : 0.0f;
        g_vchkN++; if(g_!=(th_>0) || d_>0.15f) g_vchkBad++; if(d_>g_vchkMax) g_vchkMax=d_;
        if(g_vchkN>=VCHK_N || g_vchkBad>VCHK_BAD){ g_vchkDone=1; if(g_vchkBad>VCHK_BAD) g_vertShort=0;
          int tp0=g_toPkt; g_toPkt=0; puts_("VERTCHK "); int_((int)g_vchkN); puts_(" vertical rays cast both ways: "); int_((int)g_vchkBad); puts_(" differ (hit / no hit or > 0.15 m), largest height difference "); flt_(g_vchkMax);
          puts_(g_vertShort?" m -> the terrain-height short cut stays ON":" m -> short cut OFF for this session"); flush_(); g_toPkt=tp0; } } }
    else th_=terrRay(st,v,tp,tn);
    if(th_>0){ float dx=tp[0]-st[0],dy=tp[1]-st[1],dz=tp[2]-st[2], d=__builtin_sqrtf(dx*dx+dy*dy+dz*dz);
      if(!kind || d<*dist){ kind=2; *dist=d; *obj=0; for(int i=0;i<3;i++){ pos[i]=tp[i]; nrm[i]=tn[i]; } } }
    QueryPerformanceCounter(&q2); g_brObjUs=dcUs(q0,q1); g_brTerUs=dcUs(q1,q2); g_dcObjUs+=g_brObjUs; g_dcTerUs+=g_brTerUs; if(vert){ g_dcVertN++; g_dcVertUs+=g_brObjUs+g_brTerUs; } }
  return kind; }
/* v45: find soldier -> body collision object link. v44 bridge: bot3 (soldier 0x1FB9B228) down ray hit its own body 0x18E98820,
   vt 0x8EB128 (same type as the player's own body in the v39-v41 F4 tests). Scan soldier memory (and one pointer level) for it. */
static u8 g_bodyScanned[MAXOBJ]; static int g_bodyLogs;
static void bodyScan(int k){ u32 so=g_aiSoldier[k]; if(!so || g_bodyScanned[k] || g_bodyLogs>=40) return; g_bodyScanned[k]=1; int found=0;
  for(int off=0;off<0x800;off+=4){ if(IsBadReadPtr((void*)(so+off),4)) break; u32 q=*(u32*)(so+off);
    if(q>0x10000 && !IsBadReadPtr((void*)q,8) && *(u32*)q==0x8EB128){ puts_("BODY soldier="); hex_(so); puts_(" [+"); hex_((u32)off); puts_("]="); hex_(q); puts_(" flags="); hex_(*(u32*)(q+4)); flush_(); g_bodyLogs++; found++; } }
  if(!found){ for(int off=0;off<0x400 && found<4;off+=4){ if(IsBadReadPtr((void*)(so+off),4)) break; u32 q=*(u32*)(so+off); if(q<0x10000 || IsBadReadPtr((void*)q,0x100)) continue;
      for(int o2=0;o2<0x100;o2+=4){ u32 r=*(u32*)(q+o2); if(r>0x10000 && !IsBadReadPtr((void*)r,8) && *(u32*)r==0x8EB128){
          puts_("BODY2 soldier="); hex_(so); puts_(" [[+"); hex_((u32)off); puts_("]+"); hex_((u32)o2); puts_("]="); hex_(r); flush_(); g_bodyLogs++; found++; break; } } }
    if(!found){ puts_("BODY soldier="); hex_(so); puts_(" no 0x8EB128 pointer within +0x800 or one level"); flush_(); g_bodyLogs++; } } }
/* v47: read-only memory commands so discovery runs from Python without restarting the game (user request). */
static u32 parseHex(const char **pp){ const char *p=*pp; while(*p==' ') p++; if(p[0]=='0'&&(p[1]=='x'||p[1]=='X')) p+=2; u32 v=0;
  for(;;){ char ch=*p; int d= ch>='0'&&ch<='9'?ch-'0': ch>='a'&&ch<='f'?ch-'a'+10: ch>='A'&&ch<='F'?ch-'A'+10:-1; if(d<0) break; v=v*16+(u32)d; p++; } *pp=p; return v; }
static void putId(const char *id,int idl){ char t[64]; if(idl>60) idl=60; for(int i=0;i<idl;i++) t[i]=id[i]; t[idl]=0; puts_(t); }
static volatile int g_nplan; /* 0 off, 1 native early-out path, 2 native unsupported path */
static u32 g_pCalls, g_pSkips, g_pM1, g_pM2, g_pRa[8], g_pRaN[8], g_pXv[8], g_pXvN[8], g_pTy[24], g_pTyN[24];
static u32 g_weap[MAXOBJ], g_weapCalls, g_weapLinked; static int magAmmo(int k,int *out);
static int tplName(u32 tpl,char *out,int max); 
static int a_pcoName(u32 pe, char *nm){ u32 a=pe; for(int d=0; a && d<12; d++){ if(IsBadReadPtr((void*)a,0x58)) return 0; if(*(u32*)a==0x8F8670u) return !IsBadReadPtr((void*)(a+0x4C),4) && tplName(*(u32*)(a+0x4C),nm,39); a=*(u32*)(a+0x50); } return 0; }   /* v102n: entry diag - template name of the seat PCO above an object */
/* v102 VEHICLES (step 6, 2026-11-01). The game's own sphere query, as in the E-key search 0x546340 and the repair 0x4F8210:
   scene=[0x97D764]; vec=scene->vt[0x74]() (scratch vector: +4 begin, +8 end, +0xC cap); filter {0x8EB844, mask} (accept (obj[+4] & mask) == mask,
   0x5093E0); scene->vt[0x38](&pos, radius, vec, &filter). Mask 0x400 = entry points (0x546340 pushes 0x400; class check template vt[0xC]() ==
   [0x8DCCBC], ifc = obj->vt[8]([0x8DCBAC])). PCO from the entry exactly as 'use' does (verified t98d): e2 = ifc->vt[0x48](), cst = e2->vt[8]([0x8DCBE8]),
   0x508DE0(cst), 0x406840() -> PCO; team = PCO vt[0x74]() (0 = empty / neutral; the E code refuses another team). Root = topmost PCO
   (vt 0x8F8670) up the parents [o+0x50] (tank MG seat -> tower -> ... -> tank). Health = 0x484900 armor component (as B field 41).
   Crew = every bot / the human whose controlled object ([P+0x64] != body, or a kind-1 row's soldier+0x3C PCO) has this root. */
static u32 g_vehN, g_vehQ, g_vehNoRoot;
static u32 vehRoot(u32 o){ u32 r=0; for(int d=0; o && d<12; d++){ if(IsBadReadPtr((void*)o,0x58)) break; if(*(u32*)o==0x8F8670u) r=o; o=*(u32*)(o+0x50); } return r; }
/* v105h: a vehicle's position map (veh->vt[0x40]()) is an MSVC std::map<int position, seat iface>: header [map+4], root [header+4], node: +0 left,
   +8 right, +0xC key, +0x10 value, byte +0x15 = nil. Read-only replica of the game's find 0x63C8A0 [V static 2026-11-24]; 0 = no such position. */
static u32 g_seatN; static int g_dpOn=1;   /* v105h: seat command count; drive probe switch (DRIVE PROBE at onInQ) */
static u8 g_chuteMine[MAXOBJ]; static u32 g_chuteNat, g_chuteBlk;   /* v105i NATIVE CHUTE BLOCK (see onChute): rows whose parachute the brain opens */
/* v105j AIR PASSENGERS LEAVE WHEN THE BRAIN SAYS SO (USER 2026-11-24: 'a few bots got out of a C47 without the brain planning their jump ... Please
   fix this. Every action an AI in game takes should be a result of the brain'). FACTS [V BF42AI.log census 14 + bf42brain.log 17:22:16-56]: bots 3 / 9
   / 32 air-spawned into the flying C47 (SPAWNSEL 'seat in C47 ... group 100'), sat UNREGISTERED (a seated AI drives no soldier), and the v103b census
   eject threw them out 37 s later ('EJECT P 0x2677F6E0 id 251 team 2 from .. 'C47_Passenger_PCO3' exited') at h 106 m over V3_Complex; the v103r keep
   rule missed them because the row -> player map is learned through the row's OLD soldier body, which the game hands to another player after a
   respawn. The native AI then opened their chutes at once (PARAFALL: falling 10 m/s at h 82 m). NOW: an unregistered AI seated in a vehicle more than
   AIRP_H above the ground is kept and listed (g_airP); the V row says how many ('ua N'); 'ejair <root> <n>' ejects up to n of them with the game's Use,
   relinks them at once (census) and holds the native key-9 press for EJAIR_HOLD_MS for AI within EJAIR_R of that point - the brain's PARAFALL /
   para_step then owns the fall. Kept longer than AIRP_MAX_CEN censuses -> the old eject (a brain that never asks) [D]. */
#define NAIRP 64
#define AIRP_H 15.0f
#define AIRP_MAX_CEN 9
#define EJAIR_HOLD_MS 2500   /* [D] ~30 m of free fall: the brain's PARAFALL marks the row within ~1 s; it ejects only > 80 m up */
#define EJAIR_R 120.0f
static u32 g_airP[NAIRP], g_airRoot[NAIRP]; static int g_airSeen[NAIRP], g_airFirst[NAIRP], g_nairp, g_cenN; static u32 g_ejairUntil, g_ejairN, g_airKept, g_ejairHeld;
static float g_ejairPos[3];
static int airSeated(u32 P, u32 root){ return P && !IsBadReadPtr((void*)P,0xB0) && *(u32*)P==0x8C44B0u && *(u32*)(P+0x64)!=*(u32*)(P+0x98) && vehRoot(*(u32*)(P+0x64))==root; }
/* v105k NO HUMAN IS EVER MOVED (USER 2026-11-24: 'make sure planes/vehicle's don't eject players, only bots'): every DLL path that makes a player
   exit or enter a seat ('use', 'seat', 'ejair', the census eject) refuses a human player - BYTE P+0xA8 == 0 (census v103b note; every player that
   is no AI, so other humans in a multiplayer game too) or the known human P. 'use' / 'seat' take P from the bot's soldier body, and the game hands
   bodies to other players after a respawn (s8t276 RELINK facts), so a stale row could otherwise point at a human. Counted as 'humguard'. */
static u32 g_humGuard;
static int humanP(u32 P){ if(!P) return 0; if(P==g_humanP) return 1; return !IsBadReadPtr((void*)(P+0xA8),1) && *(u8*)(P+0xA8)==0; }
static int airCount(u32 root){ int n=0; for(int k=0;k<g_nairp;k++) if(g_airP[k] && g_airRoot[k]==root && g_cenN-g_airSeen[k]<=1 && airSeated(g_airP[k],root)) n++; return n; }
static u32 seatMapFind(u32 map, int key){ if(!map || IsBadReadPtr((void*)map,8)) return 0; u32 hd=*(u32*)(map+4); if(!hd || IsBadReadPtr((void*)hd,0x18)) return 0;
  u32 n=*(u32*)(hd+4), best=hd; for(int it=0; it<64; it++){ if(!n || IsBadReadPtr((void*)n,0x18)) return 0; if(*(u8*)(n+0x15)) break;
    if(*(int*)(n+0xC)<key) n=*(u32*)(n+8); else { best=n; n=*(u32*)n; } }
  if(best==hd || key<*(int*)(best+0xC)) return 0; return *(u32*)(best+0x10); }
/* v103q (s8t9 FACT: 83 census EJECTs - 66 from landing craft, 10 from planes - although v103n meant to keep those classes: vehRoot climbs to the TOP
   PCO, and a landing craft hanging on a ship / a plane parked on a carrier has the SHIP above it, so the class test saw the ship): 1 when ANY PCO on
   the parent chain of o is of a class in g_noAdopt */
static int chainNoAdopt(u32 o){ for(int d=0; o && d<12; d++){ if(IsBadReadPtr((void*)o,0x58)) break;
    /* v103r (s8t10 FACT: still 25 EJECTs from 'Lcvp' / 'Daihatsu' and 7 from planes with v103q - the seat itself is the craft root ('Lcvp' =
       [P+0x64]'s template): the PCO-vtable test (0x8F8670) is not met by every craft class -> the template's vehicleType is read for every
       object on the chain whose template has a name (tplName). Enum [V static 0x4C5380 jump table]: 0 HeavyTank 1 LightTank 2 Artillery 3 Apc
       4 ScoutCar 5 Fighter 6 DiveBomber 7 Bomber 8 AAGun 9 StationaryMG 10 Destroyer 11 Battleship 12 Carrier 13 Submarine 14 Lcvp 16 LevelBomber
       17 ArmoredCar 18 TankHunter 19 ATGun */
    /* AUDIT v103u: the template type is trusted on the seat itself (d 0) and on PCO-vtable objects only - [tpl+0x200] of other classes is
       not the vehicleType [U], and a stray match there would leave a tank crew native (adoptSeat NOADOPT) */
    if(d==0 || *(u32*)o==0x8F8670u){ u32 tp=*(u32*)(o+0x4C); char nm[64]; nm[0]=0;
      if(tp && !IsBadReadPtr((void*)(tp+0x200),4) && tplName(tp,nm,63)){ int vty=*(int*)(tp+0x200); if(vty>=0 && vty<32 && ((g_noAdopt>>vty)&1)) return 1; } }
    o=*(u32*)(o+0x50); } return 0; }
/* v105m BEACHED LANDING CRAFT EJECT (USER 2026-11-28 18:23 Omaha: 'Bots however are still routinely not ejecting from their landing crafts despite
   the landing crafts being on shore'). FACTS [V BF42AI_20261128_182343_r1.log + replay_20261128-182334 + bf42brain.log]: 27 Allied players were
   UNREG in censuses 5-18, most SEATED in Lcvp_Omaha / _2 / _3 lying at the beach ((945,931), (985,945), (1022,945), (905,940)) - respawned into the
   craft's seats with no SPAWNHOOK / SEATLINK (rows 2 / 32: 'SPAWNPREF .. -> 72', 'SPAWNPICK', then nothing), so no brain row drove them: they sat
   until the 2nd-census EJECT (replay: 11-18 s seated) or for good - ids 252 / 222 ('row -1 .. seated 1' in censuses 13-15, never ejected: v103r
   keeps a player a row once matched) sat 27 s in Lcvp_Omaha at (985,945) until it was destroyed. NOW [D]: an unregistered alive AI seated in a
   landing craft (vehicleType 14 on its seat chain - chainVty, read as chainNoAdopt reads it) whose root lies less than LC_BEACH_H above the terrain
   under it (Omaha: hull y 15.6, sea level 17.6 -> water under ~6 m; sea spawns ~15 m) is EJECTed at its FIRST census sighting and the v103r /
   chainNoAdopt / air keeps do not apply; on foot its AI calls setInput, the DLL registers it, the brain's exit walk takes it ('.. beached Lcvp'). */
#define LC_BEACH_H 4.0f
static int chainVty(u32 o, int want){ for(int d=0; o && d<12; d++){ if(IsBadReadPtr((void*)o,0x58)) break;
    if(d==0 || *(u32*)o==0x8F8670u){ u32 tp=*(u32*)(o+0x4C); char nm[64]; nm[0]=0;
      if(tp && !IsBadReadPtr((void*)(tp+0x200),4) && tplName(tp,nm,63) && *(int*)(tp+0x200)==want) return 1; }
    o=*(u32*)(o+0x50); } return 0; }
/* v105n: v105m's chainVty(seat, 14) never matched in the 18:40 round (37 EJECTs from 'LcvpPassangerPCO*' / 'Lcvp_GunnerPCO', 0 'beached Lcvp') -
   the landing craft is also known by its templates' names on the seat chain ('Lcvp*', 'Daihatsu*', 'Higgins*') */
static int subCI(const char *s, const char *w){ for(; *s; s++){ int k=0; while(w[k]){ char a=s[k], b=w[k]; if(!a) return 0; if(a>='A'&&a<='Z') a+=32; if(a!=b) break; k++; } if(!w[k]) return 1; } return 0; }
static int landingChain(u32 o){ if(chainVty(o,14)) return 1;
  for(int d=0; o && d<12; d++){ if(IsBadReadPtr((void*)o,0x58)) break; u32 tp=*(u32*)(o+0x4C); char nm[64]; nm[0]=0;
    if(tp && tplName(tp,nm,63) && (subCI(nm,"lcvp") || subCI(nm,"daihatsu") || subCI(nm,"higgins"))) return 1;
    o=*(u32*)(o+0x50); } return 0; }
/* v102j: RotationalBundle family (see gunParts) */
static int lodKids(u32 o, u32 *f, u32 *l);   /* v102l */
/* v102q: the game-logic object (vt 0x8D8DA8, 'use' / enter calls) was only learned from the first projectile impact (onImpact self). Before that:
   look once (per 5 s) for a pointer to it in the game's .data section (0x952000..0xA92A8C, PE section table) - [U] which global holds it. */
static u32 g_glScanT, g_glFromScan;
static void glScan(void){ u32 t=GetTickCount(); if(g_gl || (g_glScanT && t-g_glScanT<5000)) return; g_glScanT=t?t:1;
  for(u32 a=0x952000u; a<0xA92A88u; a+=4){ if(!(a&0xFFF) && IsBadReadPtr((void*)a,0x1000)){ a+=0xFFC; continue; } u32 v=*(u32*)a; if(v<0x01000000u || (v&3)) continue;
    if(IsBadReadPtr((void*)v,4)) continue; if(*(u32*)v==0x8D8DA8u){ g_gl=v; g_glFromScan=a; break; } }
  { int tp0=g_toPkt; g_toPkt=0; puts_("GLSCAN "); if(g_gl){ puts_("found "); hex_(g_gl); puts_(" in global "); hex_(g_glFromScan); } else puts_("none"); flush_(); g_toPkt=tp0; } }
static int isRotB(u32 vt){ return vt==0x8FE1B0u||vt==0x8FB838u||vt==0x8FE4A0u||vt==0x8FE6B8u||vt==0x8FEB78u||vt==0x8FEC80u||vt==0x8FD2F4u; }
static u32 seatOf(int i){ if(g_kind[i]==1){ u32 so=g_aiSoldier[i]; if(so && !IsBadReadPtr((void*)(so+0x3C),4)){ u32 c=*(u32*)(so+0x3C); if(c && !IsBadReadPtr((void*)c,4) && *(u32*)c==0x8F8670u) return c; } return 0; }
  u32 bo=(g_kind[i]==2 && g_aiSoldier[i])?botBody(i):0; u32 P=(bo && !IsBadReadPtr((void*)(bo+0x418),4))?*(u32*)(bo+0x418):0;
  if(P && !IsBadReadPtr((void*)P,0xA0) && *(u32*)P==0x8C44B0u && *(u32*)(P+0x64)!=*(u32*)(P+0x98)) return *(u32*)(P+0x64); return 0; }
typedef void (__attribute__((thiscall)) *QFn)(void*,float*,float,u32,u32*);
/* v102y (USER 2026-11-02 s7t24: a Priest sat driver-only - the gunner-seat 'use' got noentry; the noentry diag listed only 6 entries and the
   first one is always the caller's own (d 0.000, r 3.0, occ 1, no PCO name), so the vehicle's seat entries could be cut off; s7t23: the entered
   Priest gunner PCO printed template name '' -> no name matching). seatEntry: entries of vehicle 'root' (walk the seat object's parents +0x50
   up to 12: root among them) of the wanted kind (gun 1 = the first PCO (vt 0x8F8670) above the seat object is NOT the root = a child seat PCO;
   gun 0 = it IS the root = driver), seat FREE by the game's own test (pe->QI([0x8DCBC4]), pe->vt[0x14] = 0, the 0x546340 rule), nearest within
   rmax (3D) -> its interface (what 0x546340 returns). Sphere query as the diag (scene [0x97D764], mask 0x400, 6 m). *nseen = entries of that
   vehicle + kind, *nocc = of them occupied. */
static u32 seatEntry(float *pp, u32 root, int gun, float rmax, int *nseen, int *nocc, float *dbest){
  u32 sc=*(u32*)0x97D764; *nseen=0; *nocc=0; *dbest=-1.0f;
  if(!pp || !root || !callable(sc,0x74) || !callable(sc,0x38)) return 0;
  u32 vec=((Fn0)*(u32*)(*(u32*)sc+0x74))((void*)sc); if(!vec || IsBadReadPtr((void*)vec,0x10)) return 0;
  *(u32*)(vec+8)=*(u32*)(vec+4); float q3[3]={pp[0],pp[1],pp[2]}; u32 filt[2]={0x8EB844u,0x400u};
  ((QFn)*(u32*)(*(u32*)sc+0x38))((void*)sc,q3,6.0f,vec,filt);
  u32 *b=*(u32**)(vec+4), *e=*(u32**)(vec+8); u32 best=0; float bd=1e9f;
  if(!b || e<b || e-b>=4096 || IsBadReadPtr(b,(u32)((e-b)*4+4))) return 0;
  for(u32 *q=b; q<e; q++){ u32 o=*q;
    if(!callable(o,0x8) || !callable(o,0x34) || IsBadReadPtr((void*)(o+0x4C),4)) continue; u32 t=*(u32*)(o+0x4C);
    if(!callable(t,0xC) || ((Fn0)*(u32*)(*(u32*)t+0xC))((void*)t)!=*(u32*)0x8DCCBC) continue;
    float *ep=(float*)((Fn0)*(u32*)(*(u32*)o+0x34))((void*)o); if(!ep || IsBadReadPtr(ep,12)) continue;
    float dx=ep[0]-pp[0], dy=ep[1]-pp[1], dz=ep[2]-pp[2], d=__builtin_sqrtf(dx*dx+dy*dy+dz*dz);
    u32 ifc=((Fn1)*(u32*)(*(u32*)o+0x8))((void*)o,*(u32*)0x8DCBAC), pe=0;
    if(ifc && callable(ifc-0x11C,0xDC)) pe=((Fn0)*(u32*)(*(u32*)(ifc-0x11C)+0xDC))((void*)(ifc-0x11C));
    if(!pe) continue;
    /* v104p (USER 2026-11-17 'lets do this now'. FACT [V logs s7t25 .. 2026-11-16, base game and FH]: 'seen 0' on EVERY targeted request - 313 of 313
       on Guadalcanal, 149 of 149 on FH Fall Weiss. [V static BF1942.exe 0x54641d-0x546568]: pe = entry->vt[0xDC]() is an INTERFACE pointer, not
       an object; the game turns it into the seat's object with 0x406820 = pe->vt[0x08]([0x8DCBE8]) before it walks the parents (0x508DE0, +0x50)
       to the vehicle; the old loop walked +0x50 from the interface itself and never met the root. The game returns pe (0x546568) and Use
       calls ->vt[0x48]() on it - the old code returned the entry's 0x8DCBAC interface instead): so = the seat's object; driver = so IS the
       root; gunner = any other seat object under the root. Reach: rmax or the entry's own radius. */
    u32 so=callable(pe,0x8)?((Fn1)*(u32*)(*(u32*)pe+0x8))((void*)pe,*(u32*)0x8DCBE8):0; if(!so) continue;
    u32 a=so, first=0; int under=0;
    for(int k=0; a && k<12; k++){ if(IsBadReadPtr((void*)a,0x58)) break; if(!first && *(u32*)a==0x8F8670u) first=a; if(a==root){ under=1; break; } a=*(u32*)(a+0x50); }
    if(!under) continue;
    { int drv=(so==root); (void)first; if(drv!=(gun==0)) continue; }   /* strict: a seat object of another class under the root is not the driver */
    (*nseen)++; int occ=2;
    if(callable(pe,0x8)){ u32 qi=((Fn1)*(u32*)(*(u32*)pe+0x8))((void*)pe,*(u32*)0x8DCBC4); if(qi && callable(pe,0x14)) occ=((Fn0)*(u32*)(*(u32*)pe+0x14))((void*)pe)&0xFF; }
    if(occ!=0){ (*nocc)++; continue; }
    { float er=IsBadReadPtr((void*)(t+0x1E4),4)?0.0f:*(float*)(t+0x1E4);   /* v104p: in reach = within rmax OR inside the entry's own radius (the game's E rule, 0x5464cb) */
      if((d<=rmax || (er>0.0f && er<60.0f && d<er)) && d<bd){ bd=d; best=pe; } } }
  if(best) *dbest=bd; return best; }
/* v103k CALIBRATION LOG (USER 2026-11-03 step 8: naval + air; the user flies / drives once while the DLL logs his inputs against the response).
   CAL t_ms seat tpl root x y z  rx ry rz  ux uy uz  fx fy fz  agl hp maxhp keys  - every 50 ms while the human is seated, every 250 ms on foot (seat '-').
   Matrix rows as in the V rows (m0-2 right, m4-6 up, m8-10 forward, m12-14 position; root vt[0x3C]); agl = y - terrain height (terrH); hp = armor
   component 0x484900 +0x38 / +0x3C as V rows. keys = GetAsyncKeyState bits of the HUMAN's keyboard: 0 W 1 S 2 A 3 D 4 Up 5 Down 6 Left 7 Right
   8 E 9 '9' 10 Space 11 LMB 12 RMB 13 Shift 14 Ctrl 15 F1..F8 any (seat switch). Velocity / rates are derived offline from consecutive lines. */
static void calLog(u32 t){ static u32 last, lastSeatLog; static u32 prevSeat; u32 P=g_humanP;
  if(!P || IsBadReadPtr((void*)P,0xB0) || *(u32*)P!=0x8C44B0u || *(u8*)(P+0xA8)!=0) return;
  u32 seat=*(u32*)(P+0x64), body=*(u32*)(P+0x98); int seated=(seat && seat!=body);
  if(t-last < (seated?50u:100u)) return; last=t;   /* v103l: on foot 250 -> 100 ms (bail-out / parachute descent) */
  float *m=0; u32 root=0; char nm[48], sn[48]; nm[0]=0; sn[0]='-'; sn[1]=0;
  if(seated){ root=vehRoot(seat); if(root && callable(root,0x3C)) m=((GetMat)(*(u32**)root)[15])((void*)root);
    if(root && !IsBadReadPtr((void*)(root+0x4C),4)) tplName(*(u32*)(root+0x4C),nm,47); if(!a_pcoName(seat,sn)){ sn[0]='?'; sn[1]=0; } }
  else m=humanMat();
  if(!m || IsBadReadPtr(m,64)) return;
  u32 keys=0;   /* v105q: always 0 in a release build (no key reads) */
#ifdef BF42AI_DEV
  for(int i=0;i<15;i++) if(GetAsyncKeyState(g_calVk[i])&0x8000) keys|=1u<<i;
  for(int f=0x70; f<=0x77; f++) if(GetAsyncKeyState(f)&0x8000) keys|=1u<<15;
  { u32 l=g_calLatch; g_calLatch&=~l; keys|=l; }   /* v103l: + every press since the last line */
#endif
  int item=-1; if(!seated && seat && !IsBadReadPtr((void*)(seat+0x3E8),1)) item=(int)*(signed char*)(seat+0x3E8);   /* v103l: on foot [P+0x64] = body; kit item index (gunFwd layout) */
  float th=0.0f; int okh=terrH(m[12],m[14],&th);
  int tp0=g_toPkt; g_toPkt=0;
  if(seat!=prevSeat || t-lastSeatLog>30000){ prevSeat=seat; lastSeatLog=t; puts_("CALSEAT "); int_((int)t); puts_(" seat "); puts_(sn); puts_(" tpl "); puts_(nm[0]?nm:"-"); puts_(" root "); hex_(root); flush_(); }
  puts_("CAL "); int_((int)t); puts_(" "); puts_(sn); puts_(" "); puts_(nm[0]?nm:"-"); puts_(" "); hex_(root);
  for(int k=12;k<15;k++){ puts_(" "); flt_(m[k]); } for(int k=0;k<3;k++){ puts_(" "); flt_(m[k]); } for(int k=4;k<7;k++){ puts_(" "); flt_(m[k]); } for(int k=8;k<11;k++){ puts_(" "); flt_(m[k]); }
  puts_(" "); if(okh) flt_(m[13]-th); else puts_("-");
  if(root){ typedef u32 (__attribute__((fastcall)) *ArmFn2)(u32); u32 X=((ArmFn2)0x484900)(root);
    if(X && !IsBadReadPtr((void*)X,0x40) && *(u32*)X==0x8DC7A8u){ puts_(" "); flt_(*(float*)(X+0x38)); puts_(" "); flt_(*(float*)(X+0x3C)); } else puts_(" - -"); }
  else puts_(" - -");
  puts_(" "); int_(item); puts_(" "); hex_(keys); flush_(); g_toPkt=tp0; }   /* v103l: item (-1 seated) before keys */
static void vehList(float cx, float cz, float rr){
  u32 sc=*(u32*)0x97D764; g_vehQ++; if(!callable(sc,0x74) || !callable(sc,0x38)){ puts_("vehs err scene\n"); return; }
  u32 vec=((Fn0)*(u32*)(*(u32*)sc+0x74))((void*)sc); if(!vec || IsBadReadPtr((void*)vec,0x10)){ puts_("vehs err vec\n"); return; }
  *(u32*)(vec+8)=*(u32*)(vec+4);   /* end = begin (keep the buffer; 0x546340 frees it, 0x4F8210 does not reset at all) */
  float th=0.0f; terrH(cx,cz,&th); float pos[3]={cx,th,cz}; if(rr<10.0f) rr=10.0f; if(rr>3000.0f) rr=3000.0f;
  u32 filt[2]={0x8EB844u,0x400u}; ((QFn)*(u32*)(*(u32*)sc+0x38))((void*)sc,pos,rr,vec,filt);
  u32 *b=*(u32**)(vec+4), *e=*(u32**)(vec+8); u32 roots[64]; int nr=0, ne=0;
  puts_("vehs n="); int_((b&&e>=b)?(int)(e-b):-1); puts_("\n");
  if(!b || e<b || e-b>16384 || IsBadReadPtr(b,(u32)((e-b)*4+4))){ puts_("vehs err results\n"); return; }   /* v102c: s6t1 n=1656 (mask 0x400 is broad) - was capped at 512 */
  for(u32 *q=b; q<e && nr<64; q++){ u32 o=*q; if(!callable(o,0x8) || IsBadReadPtr((void*)(o+0x4C),4)) continue;
    u32 t=*(u32*)(o+0x4C); if(!callable(t,0xC) || ((Fn0)*(u32*)(*(u32*)t+0xC))((void*)t)!=*(u32*)0x8DCCBC) continue;
    ne++;
    /* v102d (probe vq2: 76 entries, 0 roots with the 'use' chain applied to the query object - 0x546340 first calls vt[0xDC] on (ifc - 0x11C)):
       an EntryPoint is a CHILD object of its PCO (REFERENCE 2.6 gun parts: PCO > [Entry, Entry, holder]) -> the parents [o+0x50] lead to it. */
    u32 pco=0; { u32 a=o; for(int d=0; a && d<12; d++){ if(IsBadReadPtr((void*)a,0x58)) break; if(*(u32*)a==0x8F8670u){ pco=a; break; } a=*(u32*)(a+0x50); } }
    u32 root=vehRoot(o); if(!root || !pco){ g_vehNoRoot++; continue; } int dup=0; for(int k=0;k<nr;k++) if(roots[k]==root){ dup=1; break; } if(dup) continue; roots[nr++]=root;
    float *m=callable(root,0x3C)?((GetMat)(*(u32**)root)[15])((void*)root):0; if(!m || IsBadReadPtr(m,64)) continue;
    u32 team=0xFFFFFFFFu;   /* v102e: NO vt[0x74] on the base object - on vt 0x8F8670 it is 0x50F060 = setMatrix(mat*) ret 4 (copies 16 floats into
                              [o+0xF4]): called without an argument it crashed the game (v102d, 2026-11-01). The E code's vt[0x74] team getter is on another
                              interface object. Team = -1 here; the brain takes it from the crew (hits.team). */
    typedef u32 (__attribute__((fastcall)) *ArmFn)(u32); u32 X=((ArmFn)0x484900)(root);
    char nm[48]; nm[0]=0; tplName(*(u32*)(root+0x4C),nm,47);
    puts_("V "); hex_(root); puts_(" "); puts_(nm[0]?nm:"?"); puts_(" "); flt_(m[12]); puts_(" "); flt_(m[13]); puts_(" "); flt_(m[14]);
    puts_(" "); flt_(m[8]); puts_(" "); flt_(m[9]); puts_(" "); flt_(m[10]); puts_(" "); int_((int)team);
    if(X && !IsBadReadPtr((void*)X,0x40) && *(u32*)X==0x8DC7A8u){ puts_(" "); flt_(*(float*)(X+0x38)); puts_(" "); flt_(*(float*)(X+0x3C)); } else puts_(" - -");
    puts_(" crew"); int nc=0;
    for(int i=0;i<g_nobj;i++){ if(!g_isAI[i]) continue; u32 s2=seatOf(i); if(s2 && vehRoot(s2)==root){ puts_(nc?",":" "); int_(i); nc++; } }
    if(g_humanP && !IsBadReadPtr((void*)g_humanP,0xA0) && *(u32*)(g_humanP+0x64)!=*(u32*)(g_humanP+0x98) && vehRoot(*(u32*)(g_humanP+0x64))==root){ puts_(nc?",":" "); puts_("H"); nc++; }
    if(!nc) puts_(" -");
    puts_(" pco "); hex_(pco); puts_(" teamPco -1 ua "); int_(airCount(root));   /* v105j: + unregistered AI seated in it while airborne */
    { int np=0; for(int q=0;q<256;q++){ u32 P=g_personP[q]; if(!P || IsBadReadPtr((void*)P,0xA0) || *(u32*)P!=0x8C44B0u) continue;   /* s8t347 v105s 'pc': the person rows */
        u32 s3=*(u32*)(P+0x64); if(!s3 || s3==*(u32*)(P+0x98) || vehRoot(s3)!=root) continue; puts_(np?",":" pc "); int_(PERSON_ROW0+q); np++; } }   /* seated in it (crew stays bots + H) */
    puts_("\n"); g_vehN++; }
  puts_("vehs entries="); int_(ne); puts_(" roots="); int_(nr); puts_(" noRootTotal="); int_((int)g_vehNoRoot); puts_("\n"); }
/* v102b MINES / PACKS (static 2026-11-01, repair/disarm 0x4F8210): the same scene sphere query with mask 0x2000000 returns disarmable objects;
   the game tells mines from packs by template type id (template vt[0x1C]()) against the SOLDIER template's ids: +0x364 = landmine
   (the disarm code then looks at the soldier's item 5 = Landmine), +0x350 = ExpPack (item 4). Projectile fields +0x144 team, +0x120 owner id
   (REFERENCE 2.4, verified for bullets; for mines [U]). Row: 'M obj kind(1 mine / 2 pack) x y z team owner'. */
/* v104p KITS ON THE GROUND: the game's own search for the pick-up key (0x4AA090 [V static]): scene sphere query, mask 0x400, objects whose
   template class is [0x8DCD1C] (Kit); position = obj->vt[0x08]([0x8DCBE8])->vt[0x34](). Row 'K obj template x y z'. */
static void kitList(float cx, float cz, float rr){
  u32 sc=*(u32*)0x97D764; if(!callable(sc,0x74) || !callable(sc,0x38)){ puts_("gkits err scene\n"); return; }
  u32 vec=((Fn0)*(u32*)(*(u32*)sc+0x74))((void*)sc); if(!vec || IsBadReadPtr((void*)vec,0x10)){ puts_("gkits err vec\n"); return; }
  *(u32*)(vec+8)=*(u32*)(vec+4);
  float th=0.0f; terrH(cx,cz,&th); float pos[3]={cx,th,cz}; if(rr<5.0f) rr=5.0f; if(rr>3000.0f) rr=3000.0f;
  u32 filt[2]={0x8EB844u,0x400u}; ((QFn)*(u32*)(*(u32*)sc+0x38))((void*)sc,pos,rr,vec,filt);
  u32 *b=*(u32**)(vec+4), *e=*(u32**)(vec+8); int n=0;
  puts_("gkits n="); int_((b&&e>=b)?(int)(e-b):-1); puts_("\n");
  if(!b || e<b || e-b>16384 || IsBadReadPtr(b,(u32)((e-b)*4+4))){ puts_("gkits err results\n"); return; }
  for(u32 *q=b; q<e && n<120; q++){ u32 o=*q; if(!o || IsBadReadPtr((void*)o,0x50) || !callable(o,0x8)) continue; u32 t=*(u32*)(o+0x4C);
    if(!callable(t,0xC) || ((Fn0)*(u32*)(*(u32*)t+0xC))((void*)t)!=*(u32*)0x8DCD1C) continue;
    u32 ob=((Fn1)*(u32*)(*(u32*)o+0x8))((void*)o,*(u32*)0x8DCBE8); if(!callable(ob,0x34)) continue;
    float *pp=(float*)((Fn0)*(u32*)(*(u32*)ob+0x34))((void*)ob); if(!pp || IsBadReadPtr(pp,12)) continue;
    char nm[48]; nm[0]=0; tplName(t,nm,47);
    puts_("K "); hex_(o); puts_(" "); puts_(nm[0]?nm:"?"); puts_(" "); flt_(pp[0]); puts_(" "); flt_(pp[1]); puts_(" "); flt_(pp[2]); puts_("\n"); n++; }
  puts_("gkits found="); int_(n); puts_("\n"); }
/* v105o 'objs <id> x y z r mask word' (USER 2026-12-01: 'Allied bots don't seem to recognize when you blow up objects (i.e. bangalore on the bunker doors)'):
   the same scene sphere query as vehs / mines / gkits (mask 0 = every object: the filter accepts (obj[+4] & mask) == mask, REFERENCE 2.4) round a point;
   one row 'B ptr template flags x y z' per object whose template name holds the word (lower case). Read-only: [obj+0x4C] template name, [obj+4] flags,
   [obj+0xA4] position (REFERENCE: PCO, bodies, control points, mines). First line: 'objs <id> n=<objects in the sphere> us=<cost>'. */
static int g_objHp;   /* v105w OBJHP: set by netCommand for one '+word' objs query */
static void objList(const char *id, int idl, float cx, float cy, float cz, float rr, u32 mask, const char *word){
  u32 sc=*(u32*)0x97D764; puts_("objs "); putId(id,idl);
  if(!callable(sc,0x74) || !callable(sc,0x38)){ puts_(" err scene\n"); return; }
  u32 vec=((Fn0)*(u32*)(*(u32*)sc+0x74))((void*)sc); if(!vec || IsBadReadPtr((void*)vec,0x10)){ puts_(" err vec\n"); return; }
  *(u32*)(vec+8)=*(u32*)(vec+4);
  long long q0,q1; QueryPerformanceCounter(&q0);
  float pos[3]={cx,cy,cz}; if(rr<0.5f) rr=0.5f; if(rr>250.0f) rr=250.0f;
  u32 filt[2]={0x8EB844u,mask}; ((QFn)*(u32*)(*(u32*)sc+0x38))((void*)sc,pos,rr,vec,filt);
  u32 *b=*(u32**)(vec+4), *e=*(u32**)(vec+8); int n=(b&&e>=b)?(int)(e-b):-1;
  if(n<0 || n>16384 || IsBadReadPtr(b,(u32)(n*4+4))){ puts_(" err results\n"); return; }
  u32 ro[60]; int nr=0;
  for(u32 *q=b; q<e && nr<60; q++){ u32 o=*q; if(!o || IsBadReadPtr((void*)o,0xB4)) continue; u32 t=*(u32*)(o+0x4C); if(!t) continue;
    char nm[48]; nm[0]=0; if(!tplName(t,nm,47) || !subCI(nm,word)) continue; ro[nr++]=o; }
  QueryPerformanceCounter(&q1);
  puts_(" n="); int_(n); puts_(" us="); int_((int)dcUs(q0,q1)); puts_("\n");
  for(int k=0;k<nr;k++){ u32 o=ro[k]; char nm[48]; nm[0]=0; tplName(*(u32*)(o+0x4C),nm,47); float *pp=(float*)(o+0xA4);
    puts_("B "); hex_(o); puts_(" "); puts_(nm[0]?nm:"?"); puts_(" "); hex_(*(u32*)(o+4)); puts_(" "); flt_(pp[0]); puts_(" "); flt_(pp[1]); puts_(" "); flt_(pp[2]);
    if(g_objHp){   /* v105w OBJHP (s8t371 objective maps): the object's PlayerControlObject root (vt 0x8F8670, as vehList) and its armour hp / max -
                      radar towers / the factory have no entry point, so no 'vehs' row; read the same way as a vehicle's V row */
      u32 root=vehRoot(o); puts_(" root "); hex_(root);
      if(root){ typedef u32 (__attribute__((fastcall)) *ArmFn3)(u32); u32 X=((ArmFn3)0x484900)(root);
        if(X && !IsBadReadPtr((void*)X,0x40) && *(u32*)X==0x8DC7A8u){ puts_(" hp "); flt_(*(float*)(X+0x38)); puts_(" "); flt_(*(float*)(X+0x3C)); } else puts_(" hp - -"); }
      else puts_(" hp - -"); }
    puts_("\n"); } }
static u32 g_minesQ;
static void mineList(float cx, float cz, float rr){
  u32 sc=*(u32*)0x97D764; g_minesQ++; if(!callable(sc,0x74) || !callable(sc,0x38)){ puts_("mines err scene\n"); return; }
  u32 stpl=0; for(int i=0;i<g_nobj && !stpl;i++){ if(!g_isAI[i] || g_kind[i]!=2) continue; u32 bo=botBody(i); if(bo && !IsBadReadPtr((void*)(bo+0x4C),4)){ u32 t=*(u32*)(bo+0x4C); if(t && !IsBadReadPtr((void*)(t+0x350),0x18)) stpl=t; } }
  if(!stpl){ puts_("mines err notemplate\n"); return; }
  u32 idPack=*(u32*)(stpl+0x350), idMine=*(u32*)(stpl+0x364);
  u32 vec=((Fn0)*(u32*)(*(u32*)sc+0x74))((void*)sc); if(!vec || IsBadReadPtr((void*)vec,0x10)){ puts_("mines err vec\n"); return; }
  *(u32*)(vec+8)=*(u32*)(vec+4);
  float th=0.0f; terrH(cx,cz,&th); float pos[3]={cx,th,cz}; if(rr<5.0f) rr=5.0f; if(rr>3000.0f) rr=3000.0f;
  u32 filt[2]={0x8EB844u,0x2000000u}; ((QFn)*(u32*)(*(u32*)sc+0x38))((void*)sc,pos,rr,vec,filt);
  u32 *b=*(u32**)(vec+4), *e=*(u32**)(vec+8); int n=0;
  puts_("mines n="); int_((b&&e>=b)?(int)(e-b):-1); puts_(" idMine="); hex_(idMine); puts_(" idPack="); hex_(idPack); puts_("\n");
  if(!b || e<b || e-b>16384 || IsBadReadPtr(b,(u32)((e-b)*4+4))){ puts_("mines err results\n"); return; }
  u32 hid[24], hn[24], ho[24]; int nh=0;   /* v102c diagnostic (s6t1: n=704 found=0): histogram of template type ids, with a sample object */
  for(u32 *q=b; q<e && n<200; q++){ u32 o=*q; if(!o || IsBadReadPtr((void*)o,0x148)) continue; u32 t=*(u32*)(o+0x4C); if(!callable(t,0x1C)) continue;
    u32 id=((Fn0)*(u32*)(*(u32*)t+0x1C))((void*)t); int kind = id==idMine ? 1 : id==idPack ? 2 : 0;
    { int k=0; for(;k<nh && hid[k]!=id;k++){} if(k<nh) hn[k]++; else if(nh<24){ hid[nh]=id; hn[nh]=1; ho[nh]=o; nh++; } }
    if(rr<=30.0f && n<60){ char nm2[48]; nm2[0]=0; tplName(t,nm2,47); puts_("O "); hex_(o); puts_(" vt "); hex_(*(u32*)o); puts_(" id "); hex_(id); puts_(" "); puts_(nm2[0]?nm2:"?"); puts_(" "); flt_(((float*)(o+0xA4))[0]); puts_(" "); flt_(((float*)(o+0xA4))[2]); puts_("\n"); }
    if(!kind) continue;
    float *pp=(float*)(o+0xA4); puts_("M "); hex_(o); puts_(" "); int_(kind); puts_(" "); flt_(pp[0]); puts_(" "); flt_(pp[1]); puts_(" "); flt_(pp[2]);
    puts_(" "); int_(*(int*)(o+0x144)); puts_(" "); hex_(*(u32*)(o+0x120)); puts_("\n"); n++; }
  puts_("mines ids"); for(int k=0;k<nh;k++){ char nm3[48]; nm3[0]=0; tplName(*(u32*)(ho[k]+0x4C),nm3,47); puts_(" "); hex_(hid[k]); puts_(":"); int_((int)hn[k]); puts_(":"); puts_(nm3[0]?nm3:"?"); } puts_("\n");
  puts_("mines found="); int_(n); puts_("\n"); }
/* v102 GRENADE STRENGTH (static trace 2026-11-01): weapon event handler 0x53EAD0 (FireArms vt[0x98]); event 6 = Fire: for
   velocityDependentOnHeat weapons heat [W+0x268] := 1.0 and throw at once (0x53ECDD..0x53ED28) -> full template velocity (the measured
   constant 25 m/s). Event 7 = AltFire (soldier 0x4F90E3; ExpPack -> Detonator switch on the same event, USER: RMB): sets the charge flag
   [W+0x254] = 1 (0x53ED56); the weapon update 0x53E970 adds heatAddWhenFire (+0x4FC) per update while the flag is set (flag cleared each
   update, cap 1.0); an update with the flag clear and heat > 0.01 throws (0x53E9AF -> 0x53D7B0) with velocity = template velocity x heat
   (0x53CEB2). Encoder: slot 23 AltFire needs input mask bit 23 (0x800000, 0x484123). 'gheat i h ms' sets mask bit 23 and holds slot 23 = 1
   until [W+0x268] >= h (W = the current item, body+0x11C vt[0x14]([body+0x3E8]) as the game's 0x4F8F27), then 0 (= release = throw). */
static u32 g_ghUntil[MAXOBJ], g_ghW[MAXOBJ], g_ghN; static float g_ghTarget[MAXOBJ], g_ghRel[MAXOBJ]; static int g_ghFrames[MAXOBJ], g_ghWhy[MAXOBJ];
static u32 curWeapon(int i){ u32 bo=botBody(i); if(!bo || IsBadReadPtr((void*)bo,0x3F0) || !callable(bo+0x11C,0x14)) return 0;
  u32 w=((Fn1)*(u32*)(*(u32*)(bo+0x11C)+0x14))((void*)(bo+0x11C),*(u32*)(bo+0x3E8)); return (w && !IsBadReadPtr((void*)w,0x270))?w:0; }
/* v102 'alt i ms': AltFire (slot 23, mask bit 23 like gheat) held for ms - soldier event 7 (0x4F90E3): ExpPack in hand -> select item 11
   (Detonator, 0x4F8D94); Detonator in hand -> event 13 -> select 4 (ExpPack). USER: RMB switches to the detonator. */
static u32 g_altUntil[MAXOBJ], g_altN;
static void altWrite(int k,float *in){ if(!g_altUntil[k]) return; u32 t=GetTickCount();
  if((int)(g_altUntil[k]-t)>0){ *(u32*)(g_obj[k]+0xE0)|=0x800000u; in[23]=1.0f; } else { in[23]=0.0f; g_altUntil[k]=0; } }
/* v104p KIT PICK-UP (USER 2026-11-17: 'could you add the ability for bots to pick up kits? For a human player, you press G'). [V static
   BF1942.exe]: input name table 0x556xxx: c_PIDrop = slot 25 (24 = c_PIReload). The server's input pass tests mask bit 25 + the slot value
   (0x4aafdc-0x4aaff8), then: on foot (soldier template class [0x8DCD10]), not busy (0x4F6FC0), 2.0 s since the last pick-up ([P+0xB8], const
   [0x8DBA48]), nearest Kit-template object ([0x8DCD1C]) within 1.1 m of the soldier (0x4AA090: scene sphere query, mask 0x400), one more
   check kit vt[0x20]() against 0x4A8170(soldier)->vt[0x24]() [U what it compares], then GameLogic vt[0x40](kit, P, soldier, 1).
   'kitpick <i> <ms 30..600>' holds slot 25 = 1 with its mask bit, like 'alt' holds 23. [U live: nothing of it has run] */
static u32 g_kpUntil[MAXOBJ], g_kpN;
static void kpWrite(int k,float *in){ if(!g_kpUntil[k]) return; u32 t=GetTickCount();
  if((int)(g_kpUntil[k]-t)>0){ *(u32*)(g_obj[k]+0xE0)|=0x2000000u; in[25]=1.0f; } else { in[25]=0.0f; g_kpUntil[k]=0; } }
static void gheatWrite(int k,float *in){ altWrite(k,in); kpWrite(k,in); if(!g_ghUntil[k]) return; u32 t=GetTickCount(); u32 w=g_ghW[k];
  float h=(w && !IsBadReadPtr((void*)(w+0x268),4))?*(float*)(w+0x268):-1.0f;
  int why = (h<0.0f)?3 : (h>=g_ghTarget[k])?1 : ((int)(g_ghUntil[k]-t)<=0)?2 : 0;
  if(!why){ *(u32*)(g_obj[k]+0xE0)|=0x800000u; in[23]=1.0f; g_ghFrames[k]++; }
  else { in[23]=0.0f; g_ghRel[k]=h; g_ghWhy[k]=why; g_ghUntil[k]=0; } }

static void flyCmd(const char *c); static void flyRep(const char *c);   /* v103zi */
static int g_calOn;   /* v103zl: CAL log switch */
static void netCommand(const char *c){ g_netCmds++; g_lastCmdT=GetTickCount(); if(!g_lastCmdT) g_lastCmdT=1;
  if(startsWith(c,"ctl")||startsWith(c,"fly ")||startsWith(c,"mv ")||startsWith(c,"ddrv ")){ g_lastCtlT=g_lastCmdT;   /* v105v HANDBACK: the brain drives */
    if(g_nativeAll){ g_nativeAll=0; puts_("NATIVE 0: a driving command - the brain takes the bots again"); flush_(); } }   /* review: any driving command, not only ctl */
  if(startsWith(c,"native ")){ g_nativeAll=(c[7]=='1'); g_nativeN++; pktBegin(); puts_("native "); int_(g_nativeAll); pktEnd();   /* v105v HANDBACK (a) */
    puts_(g_nativeAll?"NATIVE 1: the brain steps aside - every AI bot is the game's own (plans, inputs, spawns)":"NATIVE 0: the brain takes the bots"); flush_(); return; }
  if(startsWith(c,"bodyw ")){ const char *p=c+6; u32 b=parseHex(&p), off=parseHex(&p), v=parseHex(&p); pktBegin(); /* v63: guarded dword write into a soldier BODY (vt 0x8EB128 only, off < 0x800, aligned). Test: reset airborne timer body+0x410 (HANDOFF 2026-10-26 eve) */
    puts_("bodyw "); hex_(b); puts_(" "); hex_(off);
    /* v64: also the soldier's rigid body (vt 0x8F7218 = [body+0x60], off < 0x400): sleep counter R+0x94 (wake 0x53F110 sets 100) */
    if(!b || (off&3) || IsBadReadPtr((void*)b,4) || !((*(u32*)b==0x8EB128u && off<0x800) || (*(u32*)b==0x8F7218u && off<0x400)) || IsBadWritePtr((void*)(b+off),4)){ puts_(" ERR"); pktEnd(); return; }
    puts_(" old="); hex_(*(u32*)(b+off)); *(volatile u32*)(b+off)=v; puts_(" new="); hex_(v); pktEnd(); return; }
  if(startsWith(c,"peek ")||startsWith(c,"scan ")){ int sc=c[0]=='s'; const char *p=c+5; while(*p==' ') p++; const char *id=p; while(*p && *p!=' ') p++; int idl=(int)(p-id);
    u32 a=parseHex(&p), n=parseHex(&p); pktBegin(); puts_(sc?"scan ":"peek "); putId(id,idl); puts_(" "); hex_(a);
    if(!sc){ if(n>1024) n=1024; if(!a || IsBadReadPtr((void*)a,n)){ puts_(" ERR unreadable"); pktEnd(); return; }
      puts_(" "); for(u32 i=0;i<n;i++){ u8 b=*(u8*)(a+i); char t[3]={"0123456789ABCDEF"[b>>4],"0123456789ABCDEF"[b&15],0}; puts_(t); } pktEnd(); return; }
    { u32 val=parseHex(&p); if(n>0x1000000) n=0x1000000; int hits=0; puts_(" val="); hex_(val); puts_(" :");
      for(u32 pg=a&~0xFFFu; pg<a+n && hits<64; pg+=0x1000){ if(IsBadReadPtr((void*)pg,0x1000)) continue;
        u32 lo=pg<a?a:pg, hi=pg+0x1000; if(hi>a+n) hi=a+n; for(u32 q=(lo+3)&~3u; q+4<=hi && hits<64; q+=4) if(*(u32*)q==val){ puts_(" "); hex_(q); hits++; } }
      pktEnd(); return; } }
  if(startsWith(c,"ping ")){ pktBegin(); puts_("pong "); puts_(c+5); pktEnd(); return; }
  if(startsWith(c,"raym ")){ const char *p=c+5; while(*p==' ') p++; const char *id=p; while(*p && *p!=' ') p++; int idl=(int)(p-id); /* v59 */
    u32 mask=parseHex(&p); float st[3],v[3]; for(int i=0;i<3;i++) st[i]=parseF(&p); for(int i=0;i<3;i++) v[i]=parseF(&p);
    float pos[3],n[3],tt; u32 o=0; int h=rayCast(st,v,mask,&o,pos,n,&tt); float d=0; if(h>0){ float dx=pos[0]-st[0],dy=pos[1]-st[1],dz=pos[2]-st[2]; d=__builtin_sqrtf(dx*dx+dy*dy+dz*dz); }
    pktBegin(); puts_("ray "); { char t[64]; if(idl>60) idl=60; for(int i=0;i<idl;i++) t[i]=id[i]; t[idl]=0; puts_(t); }
    puts_(" "); int_(h>0?1:0); puts_(" "); flt_(d); for(int i=0;i<3;i++){ puts_(" "); flt_(h>0?pos[i]:0); } for(int i=0;i<3;i++){ puts_(" "); flt_(h>0?n[i]:0); }
    puts_(" "); hex_(h>0?o:0); puts_(" "); hex_(h>0 && o && !IsBadReadPtr((void*)o,4) ? *(u32*)o : 0); puts_(" m="); hex_(mask); pktEnd(); return; }
  if(startsWith(c,"ray ") || startsWith(c,"rayx ")){ int x=c[3]=='x'; const char *p=c+(x?5:4); while(*p==' ') p++; const char *id=p; while(*p && *p!=' ') p++; int idl=(int)(p-id);
    u32 ign=0; if(x){ int bi=(int)parseF(&p); if(bi>=0 && bi<g_nobj) ign=bodyOf(g_aiSoldier[bi]); } /* rayx <id> <botIdx> ...: skip that bot's own body */
    float st[3],v[3]; for(int i=0;i<3;i++) st[i]=parseF(&p); for(int i=0;i<3;i++) v[i]=parseF(&p);
    long long rq0,rq1; QueryPerformanceCounter(&rq0);
    float pos[3]={0},n[3]={0},d; u32 o; int k=bestRay(st,v,pos,n,&d,&o,ign);
    QueryPerformanceCounter(&rq1);   /* v104j: this ray's cost goes back to the brain (field 12 'us=') - it budgets rays by time, not by count */
    pktBegin(); puts_("ray "); { char t[64]; if(idl>60) idl=60; for(int i=0;i<idl;i++) t[i]=id[i]; t[idl]=0; puts_(t); }
    puts_(" "); int_(k); puts_(" "); flt_(d); for(int i=0;i<3;i++){ puts_(" "); flt_(pos[i]); } for(int i=0;i<3;i++){ puts_(" "); flt_(n[i]); }
    puts_(" "); hex_(o); puts_(" "); hex_(o && !IsBadReadPtr((void*)o,4) ? *(u32*)o : 0); puts_(" us="); int_((int)dcUs(rq0,rq1)); puts_(" uo="); int_((int)g_brObjUs); puts_(" ut="); int_((int)g_brTerUs); pktEnd(); return; } /* v44: + hit obj, its vtable; v104k: object / terrain cost */
  if(startsWith(c,"ctl ")){ const char *p=c+4; int bi=(int)parseF(&p); float th=parseF(&p), lk=parseF(&p); int ms=(int)parseF(&p); float fi=parseF(&p), ly=parseF(&p); /* v48; v53: optional fire 0..1, lookY -1..1 (missing = 0) */
    pktBegin(); if(bi<0 || bi>=g_nobj || !g_isAI[bi]){ puts_("ctl err bad bot "); int_(bi); pktEnd(); return; }
    if(ms>10000) ms=10000; if(lk>1) lk=1; if(lk<-1) lk=-1; if(th>1) th=1; if(th<-1) th=-1; /* v70: -1..1 (backward walk test; was 0..1) */
    if(fi>1) fi=1; if(fi<0) fi=0; if(ly>1) ly=1; if(ly<-1) ly=-1; g_extFire[bi]=fi; g_extLy[bi]=ly; g_extThr[bi]=th; g_extLook[bi]=lk; g_extUntil[bi]= ms>0 ? GetTickCount()+(u32)ms : 0; if(ms>0) g_cv[bi].st=0; else g_xN[bi]=0; /* v54: release clears ctlx slots */
    if(!g_bseat[bi]) g_gunStarve[bi]=0; else if(lk!=0.0f || ly!=0.0f || fi!=0.0f) g_gunAsk=GetTickCount();   /* v107f GUNFEED */
    puts_("ctl ok "); int_(bi); pktEnd(); return; }
#ifndef BF42AI_DEV
  if(startsWith(c,"watchbot ")||startsWith(c,"watchrw ")||startsWith(c,"watchpos ")||startsWith(c,"watchin ")){ pktBegin(); puts_("watch err dev build only"); pktEnd(); return; }   /* v105q */
#else
  if(startsWith(c,"watchbot ")){ g_watchRW=0; const char *p=c+9; int bi=(int)parseF(&p); float *m=(bi>=0&&bi<g_nobj)?ownerMat(bi):0; /* v49: who writes the bot's facing? */
    pktBegin(); if(!m){ puts_("watch err no matrix"); pktEnd(); return; }
    for(int k=0;k<8;k++){ g_wAddr[k]=g_wCnt[k]=0; g_cnN[k]=0; } g_watchAddr=(u32)&m[8]; g_armReq=1;
    puts_("watch ok "); int_(bi); puts_(" addr="); hex_(g_watchAddr); pktEnd(); return; }
  if(startsWith(c,"watchrw ")){ const char *p=c+8; int bi=(int)parseF(&p); int sl=(int)parseF(&p); /* v61: who READS input slot sl (throttle = 3)? */
    pktBegin(); if(bi<0||bi>=g_nobj||sl<0||sl>=NUM_INPUT){ puts_("watch err"); pktEnd(); return; }
    for(int k=0;k<8;k++){ g_wAddr[k]=g_wCnt[k]=0; g_cnN[k]=0; } g_watchRW=1; g_watchAddr=g_obj[bi]+4u*(u32)sl; g_armReq=1;
    puts_("watch ok "); int_(bi); puts_(" rw slot "); int_(sl); puts_(" addr="); hex_(g_watchAddr); pktEnd(); return; }
  if(startsWith(c,"watchpos ")||startsWith(c,"watchin ")){ g_watchRW=0; int ps=c[5]=='p'; const char *p=c+(ps?9:8); int bi=(int)parseF(&p); int sl=ps?0:(int)parseF(&p); /* v53 */
    float *m=(bi>=0&&bi<g_nobj)?ownerMat(bi):0; pktBegin();
    if(bi<0||bi>=g_nobj||(ps&&!m)||(!ps&&(sl<0||sl>=NUM_INPUT))){ puts_("watch err"); pktEnd(); return; }
    for(int k=0;k<8;k++){ g_wAddr[k]=g_wCnt[k]=0; g_cnN[k]=0; } g_watchAddr= ps ? (u32)&m[12] : g_obj[bi]+4u*(u32)sl; g_armReq=1;
    puts_("watch ok "); int_(bi); puts_(ps?" pos.x":" slot "); if(!ps) int_(sl); puts_(" addr="); hex_(g_watchAddr); pktEnd(); return; }
#endif
  if(startsWith(c,"watchoff")){ g_watchAddr=0; g_armReq=1; pktBegin(); puts_("watch off"); pktEnd(); return; }
  if(startsWith(c,"cmdbatch ")){ const char *p=c+9; g_repBatch=parseF(&p)>0.5f; pktBegin(); puts_("cmdbatch ok "); int_(g_repBatch); pktEnd(); return; }   /* v106m */
  if(startsWith(c,"calon ")){ const char *p=c+6; g_calOn=(int)parseF(&p); pktBegin(); puts_("calon "); int_(g_calOn); pktEnd(); return; }   /* v103zl */
  if(startsWith(c,"fly ")){ flyCmd(c); return; }   /* v103zi */
  if(startsWith(c,"flyrep ")){ flyRep(c); return; }
  if(startsWith(c,"ctlx ")){ const char *p=c+5; int bi=(int)parseF(&p); int sl=(int)parseF(&p); float v=parseF(&p); pktBegin(); /* v54: ctlx <idx> <slot> <val>; slot -1 clears */
    if(bi<0||bi>=g_nobj||!g_isAI[bi]){ puts_("ctlx err bad bot"); pktEnd(); return; }
    if(sl<0){ g_xN[bi]=0; puts_("ctlx ok "); int_(bi); puts_(" cleared"); pktEnd(); return; }
    if(sl>=NUM_INPUT||sl==3||sl==4||sl==5||sl==8){ puts_("ctlx err slot (3/4/5/8 belong to ctl)"); pktEnd(); return; }
    int j; for(j=0;j<g_xN[bi]&&g_xSlot[bi][j]!=sl;j++){} if(j==g_xN[bi]){ if(j>=4){ puts_("ctlx err max 4 slots"); pktEnd(); return; } g_xN[bi]++; }
    g_xSlot[bi][j]=sl; g_xVal[bi][j]=v;
    /* v102h (step 7 vehicles): slots 0 (steer, c_PIYaw) and 23 (AltFire = tank coax, setInputFire c_PIAltFire) get their input mask bit set
       (kept), like 'jump' (bit 9) and 'gheat' (bit 23): ctlWrite / the encoder 0x483E70 only carry a slot whose mask bit is set (vp1: AI inputs
       have bit 23 clear; bit 0 is used by the 'mv' strafe on foot [U on every bot]). Reply 'maskbefore=0/1'. */
    /* v105g added slots 34-41 (c_PIRadio1-8, F1-F8) here as 'the seat keys' - WRONG: USER 2026-11-24 'its the number keys, 1-8, not the F keys that
       change seats'. v105h removed them (F1-F8 are radio commands); seats change through the 'seat' command below (the game's own number-key code). */
    { int mb=-1; if(sl==0||sl==1||sl==2||sl==23){   /* v103zi: + slots 1 / 2 (landing-craft ramp c_PIPitch, plane elevator / ailerons) */ u32 *mp=(u32*)(g_obj[bi]+(sl<32?0xE0:0xE4)); mb=(*mp>>(sl&31))&1; *mp|=(1u<<(sl&31)); }
      puts_("ctlx ok "); int_(bi); puts_(" slot "); int_(sl); puts_("="); flt_(v); if(mb>=0){ puts_(" maskbefore="); int_(mb); } pktEnd(); return; } }
  if(startsWith(c,"tplq ")){ const char *nm=c+5; char t[128]; pktBegin(); puts_("tplq "); puts_(nm); puts_(" :"); int hits=0; /* v56 */
    extern u32 g_tplRows(int k,int j); extern int g_tplCount(void);
    for(int k=0;k<g_tplCount() && hits<400;k++){ if(!tplName(g_tplRows(k,3),t,120)) continue; int eq=1; for(int j=0;;j++){ if(t[j]!=nm[j]){ eq=0; break; } if(!t[j]) break; }
      if(!eq) continue; puts_(" "); hex_(g_tplRows(k,0)); puts_(","); hex_(g_tplRows(k,1)); puts_(","); hex_(g_tplRows(k,2)); puts_(","); hex_(g_tplRows(k,3)); hits++; }
    puts_(" | n="); int_(hits); pktEnd(); return; }
  if(startsWith(c,"dmgrep")){ extern int g_dmgCount(void); extern u32 g_dmgRow(int,int); int tot=g_dmgCount(), n=tot<256?tot:256; /* v57: DMGMAX=256 */
    pktBegin(); puts_("dmgrep total="); int_(tot); puts_(" :");
    for(int i=0;i<n;i++){ int k=((tot-n+i)%256+256)%256; puts_(" "); for(int j=0;j<11;j++){ if(j) puts_(","); hex_(g_dmgRow(k,j)); } }
    pktEnd(); return; }
  if(startsWith(c,"dmgp ")){ extern u32 g_dmgProj(int,int); extern u32 g_dmgTime(int); extern int g_dmgCount(void); extern u32 g_dmgRow(int,int);
    const char *p=c+5; int n=(int)parseF(&p); int tot=g_dmgCount(); pktBegin(); puts_("dmgp "); int_(n); /* v65: n = absolute hit number (0..total-1) */
    if(n<0 || n>=tot || n<tot-256){ puts_(" ERR"); pktEnd(); return; }
    { int k=n%256; puts_(" t="); int_((int)g_dmgTime(k)); puts_(" now="); int_((int)GetTickCount()); puts_(" row=");
      for(int j=0;j<11;j++){ if(j) puts_(","); hex_(g_dmgRow(k,j)); } puts_(" proj=");
      for(int j=0;j<128;j++){ u32 v=g_dmgProj(k,j); char t[9]; for(int q=0;q<8;q++){ u32 d=(v>>(28-4*q))&15; t[q]=(char)(d<10?'0'+d:'A'+d-10);} t[8]=0; puts_(t); } }
    pktEnd(); return; }
  if(startsWith(c,"tplstat")){ extern int g_tplCount(void); extern int g_tplDropped(void); pktBegin(); puts_("tplstat records="); int_(g_tplCount()); puts_(" dropped="); int_(g_tplDropped()); pktEnd(); return; }
  if(startsWith(c,"watchrep")){ pktBegin(); puts_("watchrep addr="); hex_(g_watchAddr); puts_(" now=");
    flt_(g_watchAddr && !IsBadReadPtr((void*)g_watchAddr,4) ? *(float*)g_watchAddr : 0.0f);
    for(int k=0;k<8 && g_wAddr[k];k++){ puts_(" "); hex_(g_wAddr[k]); puts_(":"); int_((int)g_wCnt[k]); g_wCnt[k]=0; }
    puts_(" | chains"); for(int j=0;j<8;j++) if(g_cnN[j]){ puts_(" "); hex_(g_cn[j][0]); puts_(">"); hex_(g_cn[j][1]); puts_(">"); hex_(g_cn[j][2]); puts_(":"); int_((int)g_cnN[j]); }
    for(int j=0;j<8;j++) g_cnN[j]=0; pktEnd(); return; }
  if(startsWith(c,"aim ")){ const char *p=c+4; int bi=(int)parseF(&p); float dx=parseF(&p), dz=parseF(&p), pt=parseF(&p); int ms=(int)parseF(&p); /* v67 */
    if(bi<0||bi>=g_nobj) return; g_aimT[bi]=0; g_aimDx[bi]=dx; g_aimDz[bi]=dz; g_aimP[bi]=pt; g_aimUntil[bi]= ms>0 ? GetTickCount()+(u32)ms : 0; return; } /* no reply (sent every tick) */
  if(startsWith(c,"losgate")){ if(c[7]==' ') g_losGate = c[8]=='1'; pktBegin(); puts_("losgate "); int_(g_losGate); pktEnd(); return; }
  if(startsWith(c,"hpev ")){ const char *p=c+5; u32 from=(u32)parseF(&p); u32 n=g_hpN; if(n>HPMAX && from<n-HPMAX) from=n-HPMAX; /* v74 */
    pktBegin(); puts_("hpev total="); int_((int)n); puts_(" |"); u32 t=GetTickCount(); int cnt=0;
    for(u32 q=from;q<n && cnt<50;q++,cnt++){ int k=(int)(q%HPMAX); puts_(" "); int_((int)q); puts_(","); hex_(g_hpEX[k]); puts_(","); flt_(g_hpEO[k]); puts_(","); flt_(g_hpEN[k]); puts_(","); int_((int)(t-g_hpET[k])); }
    pktEnd(); return; }
  if(startsWith(c,"impacts ")){ const char *p=c+8; u32 from=(u32)parseF(&p); u32 n=g_imN; if(n>IMPMAX && from<n-IMPMAX) from=n-IMPMAX; /* v79; v79b 12 floats */
    pktBegin(); puts_("impacts total="); int_((int)n); puts_(" |"); u32 t=GetTickCount(); int cnt=0;
    for(u32 q=from;q<n && cnt<50;q++,cnt++){ int k=(int)(q%IMPMAX); puts_(" "); int_((int)q); puts_(","); int_((int)(t-g_imT[k]));
      for(int j=0;j<8;j++){ puts_(","); hex_(g_imA[k][j]); } for(int j=0;j<12;j++){ puts_(","); flt_(g_imPos[k][j]); } }
    pktEnd(); return; }
  if(startsWith(c,"pin ")){ const char *p=c+4; int k=(int)parseF(&p); pktBegin(); puts_("pin "); int_(k);   /* v85: pose-input probe */
    if(k<0 || k>=g_nobj || !g_obj[k] || IsBadReadPtr((void*)g_obj[k],0xE8)){ puts_(" bad"); pktEnd(); return; }
    float *in=(float*)g_obj[k]; u32 m=*(u32*)(g_obj[k]+0xE0);
    puts_(" lie="); flt_(in[28]); puts_(" crouch="); flt_(in[29]); puts_(" run="); flt_(in[13]); puts_(" bit28="); int_((int)((m>>28)&1)); puts_(" bit29="); int_((int)((m>>29)&1));
    puts_(" pose="); int_(g_aiSoldier[k]?bodyPose(bodyOf(g_aiSoldier[k])):-9); puts_(" own="); int_(owned(k)); puts_(" ext="); int_(extOn(k));
    { u32 B=g_perc[k]; if(B && !IsBadReadPtr((void*)B,0x238) && *(u32*)B==0x936690u){ puts_(" want="); int_(*(int*)(B+0x22C)); { u32 co=*(u32*)0xA89FB0; if(co && !IsBadReadPtr((void*)co,4)){ typedef float (__attribute__((thiscall)) *ClkFn)(void*); puts_(" clk="); flt_(((ClkFn)(*(u32**)co)[1])((void*)co)); } } puts_(" ptimer="); flt_(*(float*)(B+0x230)); puts_(" pending="); int_(*(u8*)(B+0x234)); } else puts_(" noB"); }
    puts_(" x=");
    for(int j=0;j<g_xN[k];j++){ int_(g_xSlot[k][j]); puts_(":"); flt_(g_xVal[k][j]); puts_(j+1<g_xN[k]?",":""); }
    pktEnd(); return; }
  /* v85 'dpose <k> <1|2|3>': desired pose of the native pose controller 0x7438E0 (B+0x22C; 1 stand / 2 crouch / 3 prone, compared with
     soldier vt[0x9C]). Same rule as the game's setter (0x742E40 per HANDOFF 10-26: 'if !byte[B+0x234]: [B+0x22C] = arg'). Inert until sent. */
  if(startsWith(c,"dpose ")){ const char *p=c+6; int k=(int)parseF(&p), v=(int)parseF(&p); pktBegin(); puts_("dpose "); int_(k);
    u32 B=(k>=0&&k<g_nobj)?g_perc[k]:0; if(!B || IsBadReadPtr((void*)B,0x238) || *(u32*)B!=0x936690u || v<1 || v>3){ puts_(" bad"); pktEnd(); return; }
    g_dpWant[k]=v; int old=*(int*)(B+0x22C); if(!*(u8*)(B+0x234)){ *(int*)(B+0x22C)=v; puts_(" set "); } else puts_(" pending "); int_(old); puts_("->"); int_(*(int*)(B+0x22C));
    /* v86 (c1 pin: prone bot, want 1, pending 0, timer 76.2 unchanged, Lie slot 0 while the brain held 1): 0x7438E0 with want != 3,
       pending 0 and timer + 10 s (0x8DBE18) > now only writes Lie 0 and returns. When the body pose differs from v, move the timer
       10000 s into the past so the controller presses this frame (it then sets timer = now, pending = 1 itself). */
    { int cp=g_aiSoldier[k]?bodyPose(bodyOf(g_aiSoldier[k])):-1; if(cp>=0 && cp+1!=v && !*(u8*)(B+0x234)){ *(float*)(B+0x230)-=10000.0f; puts_(" kick"); } }
    pktEnd(); return; }
  if(startsWith(c,"rndx ")){ const char *p=c+5; u32 from=(u32)parseF(&p); u32 n=g_rxN; if(n>RXMAX && from<n-RXMAX) from=n-RXMAX; /* v85 */
    pktBegin(); puts_("rndx total="); int_((int)n); puts_(" |"); int cnt=0;
    for(u32 q=from;q<n && cnt<60;q++,cnt++){ int r=(int)(q%RXMAX); puts_(" "); int_((int)q); puts_(","); int_((int)g_rxQ[r]); puts_(","); int_((int)g_rxK[r]); puts_(",");
      int_((int)g_rxGo[r]); puts_(","); int_((int)g_rxFl[r]); for(int j=0;j<5;j++){ puts_(","); flt_(g_rxV[r][j]); }
      puts_(","); int_((int)g_rxSk[r]); puts_(","); hex_(g_rxSv[r]); puts_(","); hex_(g_rxSp[r]); }   /* v87 */
    pktEnd(); return; }
  if(startsWith(c,"rounds ")){ const char *p=c+7; u32 from=(u32)parseF(&p); u32 n=g_rnN; if(n>RNDMAX && from<n-RNDMAX) from=n-RNDMAX; /* v79 */
    pktBegin(); puts_("rounds total="); int_((int)n); puts_(" |"); u32 t=GetTickCount(); int cnt=0;
    for(u32 q=from;q<n && cnt<80;q++,cnt++){ int k=(int)(q%RNDMAX); puts_(" "); int_((int)q); puts_(","); hex_(g_rnP[k]); puts_(","); hex_(g_rnW[k]); puts_(","); int_((int)g_rnOwn[k]); puts_(",");
      int_((int)g_rnTeam[k]); puts_(","); int_((int)(t-g_rnT[k])); for(int j=0;j<9;j++){ puts_(","); flt_(g_rnV[k][j]); } }
    pktEnd(); return; }
  if(startsWith(c,"shots ")){ const char *p=c+6; u32 from=(u32)parseF(&p); u32 n=g_shotN; if(n>SHOTMAX && from<n-SHOTMAX) from=n-SHOTMAX; /* v72 */
    pktBegin(); puts_("shots total="); int_((int)n); puts_(" |"); u32 t=GetTickCount(); int cnt=0;
    for(u32 q=from;q<n && cnt<60;q++,cnt++){ int k=(int)(q%SHOTMAX); puts_(" "); int_((int)q); puts_(","); hex_(g_shotBody[k]); puts_(","); int_((int)(t-g_shotT[k])); }
    pktEnd(); return; }
  if(startsWith(c,"wpk")){ const char *p=c+3; if(*p==' '){ float a=parseF(&p), b=parseF(&p), g=parseF(&p);   /* v91 */
      float la=parseF(&p), bd=parseF(&p), bc=parseF(&p), bv=parseF(&p), stt=parseF(&p);
      while(*p==' ') p++; if(*p=='0'||*p=='1') g_wpAimOmni=(*p=='1');   /* v103zs arg 9, only when given */
      if(bd>=0.0f&&bd<=3.0f) g_wpBrD=bd; if(bc>-1.0f&&bc<1.0f&&bc!=0.0f) g_wpBrCos=bc; if(bv>0.0f&&bv<10.0f) g_wpBrV=bv; if(stt>=0.0f&&stt<=2.0f) g_wpStrT=stt;
      if(a>0.02f&&a<=2.0f) g_wpTau=a; if(b>=0.5f&&b<=10.0f) g_wpLook=b; if(g>-1.0f&&g<1.0f) g_wpGate=g; if(la>=0.0f&&la<=3.0f) g_wpLA=la; }
    pktBegin(); puts_("wpk tau="); flt_(g_wpTau); puts_(" lookMax="); flt_(g_wpLook); puts_(" gateCos="); flt_(g_wpGate); puts_(" lookahead="); flt_(g_wpLA); puts_(" brakeD="); flt_(g_wpBrD); puts_(" brakeCos="); flt_(g_wpBrCos); puts_(" brakeV="); flt_(g_wpBrV); puts_(" strafeT="); flt_(g_wpStrT); puts_(" aimOmni="); int_(g_wpAimOmni); puts_(" omniFrames="); int_((int)g_wpOmniN);
    puts_(" brakeN="); int_((int)g_wpBrN); puts_(" strafeN="); int_((int)g_wpStrN); puts_(" dpFix="); int_((int)g_dpFix); pktEnd(); return; }
  if(startsWith(c,"wptr ")){ const char *p=c+5; int bi=(int)parseF(&p); u32 q0=(u32)parseF(&p); pktBegin(); puts_("wptr "); int_(bi);   /* v94 */
    int s= (bi>=0 && bi<g_nobj) ? wptSlot(bi,0) : -1; if(s<0){ puts_(" none"); pktEnd(); return; }
    u32 W=g_wptW[s], lo= W>WPT_N ? W-WPT_N : 0, lost= q0<lo ? lo-q0 : 0; if(q0<lo) q0=lo; if(q0>W) q0=lo;   /* seq beyond the end = slot reused for this bot -> from the oldest kept */ u32 hi= W-q0>WPT_MAXREP ? q0+WPT_MAXREP : W;
    puts_(" from "); int_((int)q0); puts_(" next "); int_((int)hi); puts_(" now "); hex_(GetTickCount()); puts_(" lost "); int_((int)lost); puts_("\n");
    for(u32 q=q0;q<hi;q++){ WpS *o=&g_wpt[s][q%WPT_N]; hex_(o->t); puts_(" "); flt_(o->x); puts_(" "); flt_(o->y); puts_(" "); flt_(o->z); puts_(" "); flt_(o->hd); puts_(" "); flt_(o->cam); puts_(" "); flt_(o->gun);
      puts_(" "); flt_(o->lx); puts_(" "); int_(o->thr); puts_(" "); int_(o->wi); puts_("/"); int_(o->wn); puts_(" "); flt_(o->tx); puts_(" "); flt_(o->tz); puts_(" "); int_(o->fwd); puts_(" "); int_(o->side); puts_(" "); hex_(o->fl); puts_(" "); int_(o->ev); puts_("\n"); }
    pktEnd(); return; }
  if(startsWith(c,"wp ")){ const char *p=c+3; int bi=(int)parseF(&p); int ms=(int)parseF(&p); float r=parseF(&p); int n=0; /* v90, no reply */
    if(bi<0||bi>=g_nobj) return; while(*p==' ') p++;
    int had= wpOn(bi) && g_wpI[bi]<g_wpN[bi]; float ox= had ? g_wpX[bi][g_wpI[bi]] : 0.0f, oz= had ? g_wpZ[bi][g_wpI[bi]] : 0.0f;
    while(*p && n<WPMAX){ float x=parseF(&p), z=parseF(&p); g_wpX[bi][n]=x; g_wpZ[bi][n]=z; n++; while(*p==' ') p++; }
    if(r<0.05f) r=0.05f; g_wpR[bi]=r; g_wpN[bi]=n; g_wpI[bi]=0;
    int kept=0; if(had) for(int j=0;j<n;j++){ float ex=g_wpX[bi][j]-ox, ez=g_wpZ[bi][j]-oz; if(ex*ex+ez*ez<0.0004f){ g_wpI[bi]=j; kept=1; if(j>0){ g_wpAX[bi]=g_wpX[bi][j-1]; g_wpAZ[bi]=g_wpZ[bi][j-1]; } break; } }   /* v90b: keep the place on a resend */
    if(!kept){ float *mm=ownerMat(bi); if(mm){ g_wpAX[bi]=mm[12]; g_wpAZ[bi]=mm[14]; } }   /* v92: a new list starts its first segment at the bot */
    g_wpEv[bi]|= kept ? 2 : 1;   /* v94 trace: list received (1 new list -> index 0, 2 resend with the place kept) */
    g_wpUntil[bi]= (ms>0 && n>0) ? GetTickCount()+(u32)ms : 0;
    if(g_wpUntil[bi]) g_aimUntil[bi]=0; if(!g_wpUntil[bi]) g_extLook[bi]=0.0f; return; }   /* v90c: the follower turns by itself - no aim while it runs */
    /* v105f (USER 'wild shots'; [V 19:40 RNDX]: all 18 brain rounds with the aim window OFF left 23 deg (median) off the target, 257 with it on 0.08):
       a STOP ('wp i 0 0', the brain's stale-follower stop after the fight's aimt + ctl fire in the same loop) cleared the aim window, so aimFire
       passed the held trigger ungated at the walking heading. Only a follower that STARTS takes the aim away now. */
  if(startsWith(c,"mv ")){ const char *p=c+3; int bi=(int)parseF(&p); float x=parseF(&p), z=parseF(&p), sp=parseF(&p); int ms=(int)parseF(&p); /* v71, no reply */
    if(bi<0||bi>=g_nobj) return; if(sp>1) sp=1; if(sp<0) sp=0; g_mvX[bi]=x; g_mvZ[bi]=z; g_mvS[bi]=sp; g_mvUntil[bi]= ms>0 ? GetTickCount()+(u32)ms : 0; return; }
  if(startsWith(c,"humanp ")){ const char *p=c+7; u32 P=parseHex(&p); g_humanP=P; pktBegin(); puts_("humanp "); hex_(P); puts_(humanMat()?" ok":" nobody"); pktEnd(); return; } /* v76 */
  if(startsWith(c,"aimt ")){ const char *p=c+5; int bi=(int)parseF(&p); float ey=parseF(&p), ch=parseF(&p), kk=parseF(&p), hw=parseF(&p), hh=parseF(&p); int ms=(int)parseF(&p); int tb1=(int)parseF(&p); /* v69; v72 tb1 */
    if(bi<0||bi>=g_nobj||kk<0.1f) return; g_aimTB[bi]= tb1>0 ? tb1 : 0; g_aimT[bi]=1; g_atEye[bi]=ey; g_atChest[bi]=ch; g_atK[bi]=kk; g_atHW[bi]=hw; g_atHH[bi]=hh;
    g_aimUntil[bi]= ms>0 ? GetTickCount()+(u32)ms : 0; return; }
  if(startsWith(c,"gatemin")){ const char *p=c+7; if(*p==' '){ float y=parseF(&p), q=parseF(&p); if(y>=0.05f && y<=2.0f) g_gateMinY=y; if(q>=0.05f && q<=2.0f) g_gateMinP=q; }   /* v105f */
    pktBegin(); puts_("gatemin "); flt_(g_gateMinY); puts_(" "); flt_(g_gateMinP); pktEnd(); return; }
  if(startsWith(c,"aimk")){ const char *p=c+4; if(*p==' '){ float a=parseF(&p), b=parseF(&p), lm=parseF(&p); if(a>0.01f&&a<5.0f) g_tauY=a; if(b>0.01f&&b<5.0f) g_tauP=b; if(lm>=1.0f&&lm<=50.0f) g_lookMax=lm;
      while(*p==' ') p++; if(*p>='0'&&*p<='9'){ float fe=parseF(&p), fk=parseF(&p), fm=parseF(&p);   /* v103zs: optional far-error cap, only when given */
        if(fe>=0.0f&&fe<=90.0f) g_aimFarE=fe; if(fk>0.0f&&fk<=2.0f) g_aimFarK=fk; if(fm>=1.0f&&fm<=12.0f) g_aimFast=fm; } }
    pktBegin(); puts_("aimk tauY="); flt_(g_tauY); puts_(" tauP="); flt_(g_tauP); puts_(" lookMax="); flt_(g_lookMax); puts_(" farE="); flt_(g_aimFarE); puts_(" farK="); flt_(g_aimFarK); puts_(" fast="); flt_(g_aimFast); puts_(" fastFrames="); int_((int)g_aimFastN); puts_(" gateE n="); int_((int)g_geN); puts_(" meanE="); flt_(g_geN?g_geSum/g_geN:0.0f); puts_(" meanFF="); flt_(g_geN?g_geFF/g_geN:0.0f); puts_(" hist(-1..+1)="); for(int q=0;q<10;q++){ int_((int)g_geH[q]); puts_(q<9?"/":""); }puts_(" eyePose s/c/l/?="); int_((int)g_eyePose[0]); puts_("/"); int_((int)g_eyePose[1]); puts_("/"); int_((int)g_eyePose[2]); puts_("/"); int_((int)g_eyePose[3]);puts_(" frames="); int_((int)g_aimN); puts_(" noBody="); int_((int)g_aimNoBody); puts_(" fireAsk="); int_((int)g_fireAsk); puts_(" fireGo="); int_((int)g_fireGo); puts_(" noTarget="); int_((int)g_atNoTgt); puts_(" mvFrames="); int_((int)g_mvN); puts_(" wpFrames="); int_((int)g_wpFrames); puts_(" wpAdv="); int_((int)g_wpAdv); puts_(" wpEnd="); int_((int)g_wpEnd); puts_(" wpTurn="); int_((int)g_wpTurn); puts_(" losRays="); int_((int)g_losRays); puts_(" losBlocked="); int_((int)g_losBlocked); puts_(" losLowBlocked="); int_((int)g_losLow); puts_(" tgtPose s/c/l="); int_((int)g_tpStand); puts_("/"); int_((int)g_tpCrouch); puts_("/"); int_((int)g_tpLie);
    for(int q=0;q<3;q++){ puts_(q==0?" | gate s":q==1?" c":" l"); puts_(" go/notAimed/aimErr/los="); int_((int)g_goP[q]); puts_("/"); int_((int)g_dnOk[q]); puts_("/"); int_((int)g_dnErr[q]); puts_("/"); int_((int)g_dnLos[q]); } pktEnd(); return; }
  if(startsWith(c,"aimpw ")){ const char *p=c+6; int bi=(int)parseF(&p); int on=(int)parseF(&p); float K=parseF(&p);   /* v102g */
    pktBegin(); puts_("aimpw ");
    if(bi>=0 && bi<MAXOBJ){ g_aimPW[bi]=(u8)(on?1:0); g_aimPWK[bi]=K; int_(bi); puts_(" "); int_(g_aimPW[bi]); } else puts_("bad");
    puts_(" camOk="); int_((int)g_pwOk); puts_(" camFb="); int_((int)g_pwFb); pktEnd(); return; }
  if(startsWith(c,"aimw")){ if(c[4]==' ') g_aimWMode=c[5]-'0'; pktBegin(); puts_("aimw "); int_(g_aimWMode); puts_(" gunOk="); int_((int)g_gunOk); puts_(" fallback="); int_((int)g_gunFb); puts_(" srcOk="); int_((int)g_srcOk); puts_(" srcFb="); int_((int)g_srcFb); puts_(" camFound="); int_((int)g_camFound); puts_(" camMiss="); int_((int)g_camMiss);
    puts_(" meanGunBodyOffDeg="); flt_(g_gunOffN?g_gunOffSum/(float)g_gunOffN:0.0f); pktEnd(); return; }
  if(startsWith(c,"aimff")){ if(c[5]==' ') g_aimFF = c[6]=='1'; pktBegin(); puts_("aimff "); int_(g_aimFF); puts_(" aimErrWhileTargetMoving>10dps s/c/l="); int_((int)g_dnErrMov[0]); puts_("/"); int_((int)g_dnErrMov[1]); puts_("/"); int_((int)g_dnErrMov[2]); pktEnd(); return; } /* v78 */
  if(startsWith(c,"wlockbot ")){ const char *p=c+9; int bi=(int)parseF(&p); int v=(int)parseF(&p); if(bi>=0&&bi<MAXOBJ) g_wlockBot[bi]=(u8)(v!=0); return; } /* v68, no reply */
  if(startsWith(c,"wlock")){ if(c[5]==' ') g_wlock = c[6]=='1' ? 1 : c[6]=='2' ? 2 : 0; pktBegin(); puts_("wlock "); int_(g_wlock); puts_(" blocked="); int_((int)g_wlockN); pktEnd(); return; } /* v66 */
  if(startsWith(c,"nplan ")){ g_nplan = c[6]=='1' ? 1 : c[6]=='2' ? 2 : 0; g_nplanSet=1;   /* v103w */ pktBegin(); puts_("nplan "); int_(g_nplan); pktEnd(); puts_("BRIDGE: nplan "); int_(g_nplan); flush_(); return; } /* v51 */
  if(startsWith(c,"players")){ cmdPlayers(); return; }   /* v104b */
  if(startsWith(c,"nativeteam")){ const char *p=c+10; int t=(int)parseF(&p); g_nativeTeam=(t==1||t==2)?t:0; pktBegin(); puts_("nativeteam "); int_(g_nativeTeam); pktEnd(); return; }   /* v104a */
  if(startsWith(c,"own")){ if(c[3]==' ') g_own = c[4]=='1' ? 1 : c[4]=='2' ? 2 : 0; pktBegin(); puts_("own "); int_(g_own); puts_(" zeroed="); int_((int)g_ownZero); puts_(" denied="); int_((int)g_ownDeny); puts_(" planSkips="); int_((int)g_pSkips); pktEnd(); return; } /* v83 */
  if(startsWith(c,"gunseat ")){ const char *p=c+8; int bi=(int)parseF(&p); if(bi<0||bi>=MAXOBJ) return; for(int q=0;q<3;q++) g_seatOffK[bi][q]=parseF(&p); return; }   /* v100: gunseat <shooter> x y z (no reply) */
  if(startsWith(c,"ejair ")){ const char *p=c+6; u32 R=parseHex(&p); int n_=(int)parseF(&p); int done=0, tried=0;   /* v105j: ejair <root> <n> (note at g_airP) */
    if(!g_gl) glScan();
    float *rm_=(R && callable(R,0x3C))?((GetMat)(*(u32**)R)[15])((void*)R):0; if(rm_ && IsBadReadPtr(rm_,64)) rm_=0;
    if(rm_ && g_gl && !IsBadReadPtr((void*)g_gl,0x70) && *(u32*)g_gl==0x8D8DA8u){
      for(int k=0;k<g_nairp && done<n_;k++){ u32 P=g_airP[k]; if(!P || g_airRoot[k]!=R || !airSeated(P,R)) continue;
        if(humanP(P)){ g_airP[k]=0; g_humGuard++; continue; }   /* v105k: never a human */
        tried++;
        typedef u8 (__attribute__((thiscall)) *UseFn3)(void*,u32,int); ((UseFn3)0x4AABB0)((void*)g_gl,P,0);
        if(*(u32*)(P+0x64)==*(u32*)(P+0x98)){ done++; g_airP[k]=0; } } }
    if(done){ g_ejairN+=(u32)done; g_ejairPos[0]=rm_[12]; g_ejairPos[1]=rm_[13]; g_ejairPos[2]=rm_[14]; g_ejairUntil=GetTickCount()+EJAIR_HOLD_MS;
      int tp0=g_toPkt; g_toPkt=0; census(); g_toPkt=tp0; }   /* relink the ejected players now (census lines go to the log, not this reply) */
    pktBegin(); puts_("ejair "); hex_(R); puts_(" out "); int_(done); puts_(" of "); int_(tried); puts_(" total "); int_((int)g_ejairN); puts_(" kept "); int_((int)g_airKept);
    puts_(" held "); int_((int)g_ejairHeld); puts_(" humguard "); int_((int)g_humGuard); pktEnd(); return; }
  if(startsWith(c,"chute ")){ const char *p=c+6; int bi=(int)parseF(&p); int v_=(int)parseF(&p); pktBegin();   /* v105i: chute <i> 1|0 = the brain opens this bot's parachute */
    if(bi<0||bi>=g_nobj){ puts_("chute err bot"); pktEnd(); return; } g_chuteMine[bi]=(u8)(v_?1:0);
    puts_("chute "); int_(bi); puts_(" "); int_(g_chuteMine[bi]); puts_(" native "); int_((int)g_chuteNat); puts_(" blocked "); int_((int)g_chuteBlk); pktEnd(); return; }
  if(startsWith(c,"drvprobe ")){ const char *p=c+9; int v_=(int)parseF(&p); g_dpOn=v_?1:0; pktBegin(); puts_("drvprobe "); int_(g_dpOn); pktEnd(); return; }   /* v105h */
  if(startsWith(c,"inqfill ")){ const char *p=c+8; int v_=(int)parseF(&p); g_inqOn=(u32)(v_<0?0:(v_>2?2:v_)); g_inqT=0; pktBegin(); puts_("inqfill "); int_((int)g_inqOn); pktEnd(); return; }   /* v104q */
  if(startsWith(c,"inqfix ")){ const char *p=c+7; int v_=(int)parseF(&p); g_inqFix=v_?1u:0u; pktBegin(); puts_("inqfix "); int_((int)g_inqFix); pktEnd(); return; }   /* v104r */
  if(startsWith(c,"inqstat")){ pktBegin(); puts_("inqstat fill "); int_((int)g_inqOn); puts_(" calls "); int_((int)g_inqCalls); puts_(" rows "); int_(g_inqN);
    puts_(" queued "); int_((int)g_inqHad); puts_(" empty "); int_((int)g_inqEmpty); puts_(" pushed "); int_((int)g_inqPush); puts_(" fail "); int_((int)g_inqFail);
    int sh=0; for(int k=0;k<g_nobj && sh<8;k++) if(g_inqRowHad[k]+g_inqRowEmpty[k]){ puts_(" | row "); int_(k); puts_(" "); int_((int)g_inqRowHad[k]); puts_("/"); int_((int)g_inqRowEmpty[k]); sh++; }
    puts_(" | fix "); int_((int)g_inqFix); puts_(" rewritten "); int_((int)g_inqFixN); inqRows(); g_inqFixN=0;   /* v104r */
    for(int k=0;k<g_nobj;k++){ g_inqRowHad[k]=0; g_inqRowEmpty[k]=0; } g_inqCalls=g_inqHad=g_inqEmpty=g_inqPush=g_inqFail=0; pktEnd(); return; }
  if(startsWith(c,"ddrv ")){ const char *p=c+5; int bi=(int)parseF(&p); int on=(int)parseF(&p); pktBegin();   /* v104d: ddrv <i> <0|1> */
    if(bi<0||bi>=g_nobj||!g_isAI[bi]){ puts_("ddrv err bad bot"); pktEnd(); return; }
    u32 m0=*(u32*)(g_obj[bi]+0xE0); if(on && !g_ddrv[bi]){ g_ddrvOn++; g_ddrvLog[bi]=0; } g_ddrv[bi]=on?1:0;
    puts_("ddrv ok "); int_(bi); puts_(on?" on":" off"); puts_(" seated "); int_((int)g_bseat[bi]); puts_(" mask0/1/3/8 "); int_((int)(m0&1)); int_((int)((m0>>1)&1)); int_((int)((m0>>3)&1)); int_((int)((m0>>8)&1)); puts_(" writes "); int_((int)g_ddrvW); pktEnd(); return; }
  if(startsWith(c,"jump ")){ const char *p=c+5; int bi=(int)parseF(&p); int ms=(int)parseF(&p); pktBegin();   /* v97: jump <i> <ms> (30..600) */
    if(bi<0||bi>=g_nobj||!g_isAI[bi]||g_kind[bi]!=2||!(owned(bi)||extOn(bi))){ puts_("jump err bot (needs an owned or ctl infantry bot)"); pktEnd(); return; }
    if(ms<30) ms=30; if(ms>600) ms=600; u32 m0=*(u32*)(g_obj[bi]+0xE0); g_jumpUntil[bi]=GetTickCount()+(u32)ms; if(!g_jumpUntil[bi]) g_jumpUntil[bi]=1; g_jumpN++;
    puts_("jump ok "); int_(bi); puts_(" ms="); int_(ms); puts_(" maskbit9before="); int_((int)((m0>>9)&1)); puts_(" jumps="); int_((int)g_jumpN); puts_(" writes="); int_((int)g_jumpW); pktEnd(); return; }
  if(startsWith(c,"mines")){ const char *p=c+5; float cx=parseF(&p), cz=parseF(&p), rr=parseF(&p); pktBegin(); mineList(cx,cz,rr); pktEnd(); return; }   /* v102b */
  if(startsWith(c,"objs ")){ const char *p=c+5; while(*p==' ') p++; const char *id=p; while(*p && *p!=' ') p++; int idl=(int)(p-id);   /* v105o */
    float ox=parseF(&p), oy=parseF(&p), oz=parseF(&p), orr=parseF(&p); u32 om=parseHex(&p); while(*p==' ') p++;
    char w[40]; int wl=0; while(*p && *p!=' ' && *p!='\n' && *p!='\r' && wl<39){ char a=*p++; if(a>='A'&&a<='Z') a+=32; w[wl++]=a; } w[wl]=0;
    g_objHp=0; const char *wd=w; if(w[0]=='+'){ g_objHp=1; wd=w+1; wl--; }   /* v105w: '+word' = rows with root + hp */
    pktBegin(); if(!wl){ puts_("objs "); putId(id,idl); puts_(" err word\n"); } else objList(id,idl,ox,oy,oz,orr,om,wd); pktEnd(); g_objHp=0; return; }
  if(startsWith(c,"vehs")){ const char *p=c+4; float cx=parseF(&p), cz=parseF(&p), rr=parseF(&p); pktBegin(); vehList(cx,cz,rr); pktEnd(); return; }   /* v102 */
  if(startsWith(c,"gheat ")){ const char *p=c+6; int bi=(int)parseF(&p); float h=parseF(&p); int ms=(int)parseF(&p); pktBegin();   /* v102: gheat <i> <heat 0.02..1> <ms max> */
    if(bi<0||bi>=g_nobj||!g_isAI[bi]||g_kind[bi]!=2||!(owned(bi)||extOn(bi))){ puts_("gheat err bot"); pktEnd(); return; }
    if(h<0.02f) h=0.02f; if(h>1.0f) h=1.0f; if(ms<50) ms=50; if(ms>3000) ms=3000;
    u32 w=curWeapon(bi); g_ghW[bi]=w; g_ghTarget[bi]=h; g_ghUntil[bi]=GetTickCount()+(u32)ms; if(!g_ghUntil[bi]) g_ghUntil[bi]=1; g_ghFrames[bi]=0; g_ghRel[bi]=-1.0f; g_ghN++;
    puts_("gheat ok "); int_(bi); puts_(" target="); flt_(h); puts_(" w="); hex_(w); puts_(" heat0="); flt_(w?*(float*)(w+0x268):-1.0f); puts_(" mask23before="); int_((int)((*(u32*)(g_obj[bi]+0xE0)>>23)&1)); pktEnd(); return; }
  /* v102i VEHICLE PROBE / WAKE (step 7, s7t1: a brain-driven Sherman never moved or turned in 45 s with steer / throttle commanded).
     Soldiers ignore throttle while their rigid body (vt 0x8F7218) sleeps (R+0x94 = 0; wake 0x53F110 writes 100 - REFERENCE 2.3) - the same
     may hold for a parked vehicle [U]. 'vprobe i' = the bot's input slots 0 / 3 / 4 / 5 + mask + ext + ctlx, and every rigid body (a pointer at
     dword offsets 0..0x3FC of the root PCO or a child object (walk +0xF0 first child / +0x54 sibling, <= 256 objects, depth <= 5) to an object
     with vt 0x8F7218) with its sleep counter. 'vwake i' writes 100 to R+0x94 of those (cached per bot + root). */
  if(startsWith(c,"vprobe ")||startsWith(c,"vwake ")){ int wk=c[1]=='w'; const char *p=c+(wk?6:7); int bi=(int)parseF(&p); pktBegin();
    puts_(wk?"vwake ":"vprobe "); int_(bi);
    if(bi<0||bi>=g_nobj||!g_isAI[bi]){ puts_(" err bad bot"); pktEnd(); return; }
    u32 seat=seatOf(bi), root=seat?vehRoot(seat):0; puts_(" seat "); hex_(seat); puts_(" root "); hex_(root);
    if(!root){ puts_(" err not seated"); pktEnd(); return; }
    static u32 vwRoot[MAXOBJ], vwR[MAXOBJ][8], vwOff[MAXOBJ][8]; static u8 vwN[MAXOBJ];
    if(vwRoot[bi]!=root){ vwRoot[bi]=root; vwN[bi]=0; u32 st[256]; int sd[256], ns=0, seen=0; st[ns]=root; sd[ns++]=0;
      while(ns && seen<256 && vwN[bi]<8){ u32 o=st[--ns]; int d=sd[ns]; seen++; if(IsBadReadPtr((void*)o,0x400)) continue;
        for(u32 off=0; off<0x400 && vwN[bi]<8; off+=4){ u32 q=*(u32*)(o+off); if(q<0x10000u || IsBadReadPtr((void*)q,0x98) || *(u32*)q!=0x8F7218u) continue;
          int dup=0; for(int k=0;k<vwN[bi];k++) if(vwR[bi][k]==q) dup=1; if(dup) continue; vwR[bi][vwN[bi]]=q; vwOff[bi][vwN[bi]]=(seen-1)*0x10000u+off; vwN[bi]++; }
        if(d<5){ u32 ch=*(u32*)(o+0xF0); int g=0; while(ch && ns<255 && g<64 && !IsBadReadPtr((void*)ch,0x58)){ if(*(u32*)ch!=0x8EB128u){ st[ns]=ch; sd[ns++]=d+1; } ch=*(u32*)(ch+0x54); g++; } } } }
    int nw=0;
    for(int k=0;k<vwN[bi];k++){ u32 R=vwR[bi][k]; if(IsBadWritePtr((void*)(R+0x94),4) || *(u32*)R!=0x8F7218u) continue;
      puts_(" rb "); hex_(R); puts_("@"); hex_(vwOff[bi][k]); puts_(" sleep="); int_(*(int*)(R+0x94)); if(wk){ *(volatile int*)(R+0x94)=100; nw++; } }
    if(wk){ puts_(" woke="); int_(nw); }
    else { float *in=(float*)g_obj[bi]; puts_(" s0="); flt_(in[0]); puts_(" s3="); flt_(in[3]); puts_(" s4="); flt_(in[4]); puts_(" s5="); flt_(in[5]);
      puts_(" mask="); hex_(*(u32*)(g_obj[bi]+0xE0)); puts_(" ext="); int_(extOn(bi)); puts_(" own="); int_(owned(bi)); puts_(" xN="); int_(g_xN[bi]);
      for(int j=0;j<g_xN[bi];j++){ puts_(" x"); int_(g_xSlot[bi][j]); puts_("="); flt_(g_xVal[bi][j]); } }
    pktEnd(); return; }
  if(startsWith(c,"noadopt ")){ const char *p=c+8; g_noAdopt=parseHex(&p); pktBegin(); puts_("noadopt "); hex_(g_noAdopt); pktEnd(); return; }   /* v103m */
  if(startsWith(c,"release ")){ pktBegin(); puts_("release refused: no game-AI handoffs (v103x)"); pktEnd(); return; }   /* v103x USER: no handoffs */
  if(startsWith(c,"release_old ")){ const char *p=c+12; int bi=(int)parseF(&p); pktBegin();   /* v103o (retired v103x): hand a brain-boarded bot back to the native AI */
    if(bi<0||bi>=g_nobj||!g_isAI[bi]){ puts_("release err bot"); pktEnd(); return; }
    /* kind 1 (native, owned() false -> the native plan runs) with the owner matrix = the seated soldier's matrix, so isInf() keeps it a vehicle
       bot while seated and KIND-FIXes it back to brain infantry once the matrices differ (out of the seat). kind 0 would be re-set to 2 by the
       perception linker (onCond 'if(!g_kind) g_kind=2'). ctl cleared. */
    { u32 bo_=botBody(bi); g_relP[bi]=(bo_ && !IsBadReadPtr((void*)(bo_+0x418),4))?*(u32*)(bo_+0x418):0; }   /* v103s: the seated player, before the seat fields clear */
    { float *sm=g_aiSoldier[bi]?soldierMat(g_aiSoldier[bi]):0; g_bseat[bi]=0; g_bseatBody[bi]=0; g_extUntil[bi]=0; g_xN[bi]=0; g_kind[bi]=1; g_rel[bi]=1;   /* v103s */
      if(sm){ g_ownerMat[bi]=(u32)sm; g_ownerTick[bi]=GetTickCount(); }
      puts_("release "); int_(bi); puts_(" kind 1 mat "); hex_((u32)sm); pktEnd(); return; } }
  if(startsWith(c,"spawnpref ")){ cmdSpawnPref(c+10); return; }   /* v103zf */
  if(startsWith(c,"spawnresv ")){ cmdSpawnResv(c+10); return; }   /* v104c */
  if(startsWith(c,"chat ")){ cmdChat(c+5); return; }   /* v103zg */
  if(startsWith(c,"radio ")){ cmdRadio(c+6); return; }   /* v103zt */
  if(startsWith(c,"radios")){ cmdRadios(c+6); return; }   /* v103zt */
  if(startsWith(c,"spawngroups")){ cmdSpawnGroups(); return; }
  if(startsWith(c,"kitpref ")){ cmdKitPref(c+8); return; }   /* v103zu */
  if(startsWith(c,"kitguard")){ const char *p=c+8; g_kitGuard=((int)parseF(&p))?1u:0u; return; }   /* v104n */
  if(startsWith(c,"botkits")){ cmdBotKits(); return; }   /* v104o */
  if(startsWith(c,"kits")){ cmdKits(); return; }   /* v103zu */
#ifndef BF42AI_DEV
  if(startsWith(c,"seatwatch ")){ const char *p=c+10; int bi=(int)parseF(&p); pktBegin(); puts_("seatwatch "); int_(bi); puts_(" off dev build only"); pktEnd(); return; }   /* v105q: no 'err' / 'busy' (naval.py would count the send back and re-send) */
#else
  if(startsWith(c,"seatwatch ")){ const char *p=c+10; int bi=(int)parseF(&p); pktBegin(); puts_("seatwatch "); int_(bi);   /* v103w */
    u32 bo=(bi>=0 && bi<g_nobj && g_isAI[bi]) ? bodyOf(g_aiSoldier[bi]) : 0; u32 P=(bo && !IsBadReadPtr((void*)bo,0x420)) ? *(u32*)(bo+0x418) : 0;
    if(!P || IsBadReadPtr((void*)P,0xC8) || *(u32*)P!=0x8C44B0u){ puts_(" err no player"); pktEnd(); return; }
    if(g_spwBody || g_watchAddr){ puts_(" busy"); pktEnd(); return; }
    float *m=0; { u32 bv=*(u32*)bo; if(inText(*(u32*)(bv+0x3C))) m=((float *(__attribute__((thiscall)) *)(void*))*(u32*)(bv+0x3C))((void*)bo); }
    if(!m || IsBadReadPtr(m,64)){ puts_(" err no matrix"); pktEnd(); return; }
    pktEnd(); armSpw(P,bo,m,"SEATWATCH"); return; }
#endif
  if(startsWith(c,"place ")){ const char *p=c+6; int bi=(int)parseF(&p); float px=parseF(&p), py=parseF(&p), pz=parseF(&p); pktBegin();   /* v103p */
    /* v103p (s8t5 FACT: 46 of 49 ship-spawned AI sat at y 19.6 = water 20 - 0.4, inside the hull under the spawn point; the user saw soldiers
       under the destroyer): 'place i x y z' moves an UNSEATED bot's soldier object to x y z. Mirrors the game's own matrix setter 0x40F6C0
       [V static]: obj->vt[0x08](iface [0x8DCBE0]) -> if the interface has [+0x50] (physics): copy its vt[0x70]() matrix, write the position,
       vt[0x74](&m); else obj->vt[0x3C]() matrix -> vt[0x40](&m). obj = [soldier+0x3C] (the object soldierMat reads). */
    if(bi<0||bi>=g_nobj||!g_isAI[bi]||g_bseat[bi]){ puts_("place err bot"); pktEnd(); return; }
    { u32 o=g_aiSoldier[bi]; float *sm=o?soldierMat(o):0; if(!sm){ puts_("place err nomat"); pktEnd(); return; }
      /* v106u PLACEBODY (s8t466; USER 2026-12-19 200-player FH Tarawa: 'a lot of allied bots clipping on one of the destroyers seemingly unable to
         leave'). FACTS [V replay_20261219-001503 + bf42brain 00:15-00:29]: a bot that spawned INTO the co-op LVT4 at its lvtspawner (390.2,61.2,834.5)
         was 'in the water' to the brain's SPAWNFIX (Fletcher2 spawn group); 'place' moved [soldier+0x3C] = the SEATED soldier's vehicle -> the LVT4
         jumped onto Fletcher2's bow spawn point in < 0.6 s (18 times), hurt and threw the men standing there (2-5 at a time, hp 30 -> 5-23, up 2-8 m,
         into the sea), sat in the bow pocket blocking the deck walk to the stern Lcvps, slid off and stuck at the bow (VSTUCK x24); s8t132 moved a
         carrier the same way. RULE: 'place' moves only a soldier BODY ([soldier+0x3C] vt 0x8EB128, bodyOf); anything else -> 'place err seated' */
      if(!bodyOf(o)){ puts_("place err seated "); int_(bi); pktEnd(); return; }
      u32 x=*(u32*)(o+0x3C), xv=*(u32*)x; float m[16], b0=sm[12], b1=sm[13], b2=sm[14]; int path=0;
      u32 q=((u32 (__attribute__((thiscall)) *)(void*,u32))*(u32*)(xv+0x08))((void*)x,*(u32*)0x8DCBE0);
      if(q && !IsBadReadPtr((void*)q,0x54) && *(u32*)(q+0x50) && inRdata(*(u32*)q)){ u32 qv=*(u32*)q;
        float *g=((float *(__attribute__((thiscall)) *)(void*))*(u32*)(qv+0x70))((void*)q);
        if(g && !IsBadReadPtr(g,64)){ for(int k=0;k<16;k++) m[k]=g[k]; m[12]=px; m[13]=py; m[14]=pz; ((void (__attribute__((thiscall)) *)(void*,float*))*(u32*)(qv+0x74))((void*)q,m); path=1; } }
      if(!path){ float *g=((float *(__attribute__((thiscall)) *)(void*))*(u32*)(xv+0x3C))((void*)x);
        if(g && !IsBadReadPtr(g,64) && inText(*(u32*)(xv+0x40))){ for(int k=0;k<16;k++) m[k]=g[k]; m[12]=px; m[13]=py; m[14]=pz; ((void (__attribute__((thiscall)) *)(void*,float*))*(u32*)(xv+0x40))((void*)x,m); path=2; } }
      sm=soldierMat(o); puts_("place "); int_(bi); puts_(" path "); int_(path); puts_(" from "); flt_(b0); puts_(" "); flt_(b1); puts_(" "); flt_(b2);
      if(sm){ puts_(" now "); flt_(sm[12]); puts_(" "); flt_(sm[13]); puts_(" "); flt_(sm[14]); } pktEnd(); return; } }
  if(startsWith(c,"pull ")){ const char *p=c+5; int bi=(int)parseF(&p); pktBegin();   /* v103m: adopt one seated bot whatever its vehicle class */
    if(bi<0||bi>=g_nobj||!g_isAI[bi]){ puts_("pull err bot"); pktEnd(); return; }
    if(!g_bseat[bi]){ g_forceAdopt=1; adoptSeat(bi); g_forceAdopt=0; }
    puts_("pull "); int_(bi); puts_(g_bseat[bi]?" adopted":" notseated"); puts_(" kind "); int_(g_kind[bi]); pktEnd(); return; }
  if(startsWith(c,"adopt")){ if(c[5]==' ') g_adopt = c[6]=='1'; pktBegin(); puts_("adopt "); int_(g_adopt); puts_(" adopted="); int_((int)g_adoptN); pktEnd(); return; }   /* v102l */
  if(startsWith(c,"tree ")){ const char *p=c+5; int bi=(int)parseF(&p); pktBegin();   /* v102j: 'tree i' = the bot's seat subtree: depth:vt:template:firstChild for up to 60 nodes */
    puts_("tree "); int_(bi);
    if(bi<0||bi>=g_nobj||!g_isAI[bi]){ puts_(" err bad bot"); pktEnd(); return; }
    u32 seat=seatOf(bi); puts_(" seat "); hex_(seat);
    if(!seat||IsBadReadPtr((void*)seat,0xF8)){ puts_(" err not seated"); pktEnd(); return; }
    u32 st[64]; int sd[64], ns=0, nn=0; st[ns]=seat; sd[ns++]=0;
    while(ns && nn<60 && g_plen<59000){ u32 o=st[--ns]; int d=sd[ns]; if(!o||IsBadReadPtr((void*)o,0xF8)) continue; nn++;
      u32 vt=*(u32*)o, t=*(u32*)(o+0x4C); char nm[40]; nm[0]=0; if(t && !IsBadReadPtr((void*)t,4)) tplName(t,nm,39);
      puts_(" "); int_(d); puts_(":"); hex_(vt); puts_(":"); puts_(nm[0]?nm:"?"); puts_(":"); hex_(*(u32*)(o+0xF0));
      if(isRotB(vt) && t && !IsBadReadPtr((void*)(t+0x248),8)){ puts_(":in"); int_(*(int*)(t+0x248)); puts_("/"); int_(*(int*)(t+0x24C)); }
      if(d<7 && vt!=0x8EB128u && (vt!=0x8F8670u || d==0)){ u32 ch=*(u32*)(o+0xF0); int g=0; u32 tmp[24]; int nt=0; u32 lf,ll;
        if(lodKids(o,&lf,&ll)){ puts_(":lod"); int_((int)((ll-lf)/4)); for(u32 q=lf;q<ll && nt<24;q+=4) tmp[nt++]=*(u32*)q; ch=0; }   /* v102l: LodObject vector */
        while(ch && g<24 && !IsBadReadPtr((void*)ch,0x58)){ tmp[nt++]=ch; ch=*(u32*)(ch+0x54); g++; }
        while(nt && ns<63){ st[ns]=tmp[--nt]; sd[ns++]=d+1; } } }
    pktEnd(); return; }
  if(startsWith(c,"gldump ")){ const char *p=c+7; int off=(int)parseF(&p), n=(int)parseF(&p); pktBegin(); puts_("gldump ");   /* v103zz TICKET PROBE (USER s8t97: 'Do commanders account for ticket counts and ticket bleed?'): GameLogic words [off, off+4n) as hex - the brain logs them every 30 s to find the ticket fields offline [U where the tickets live] */
    if(!g_gl) glScan();
    if(off<0||off>0x4000||n<1||n>256||!g_gl||IsBadReadPtr((void*)(g_gl+off),(u32)n*4)){ puts_("bad"); pktEnd(); return; }
    hex_(g_gl); puts_(" "); int_(off); for(int k=0;k<n;k++){ puts_(" "); hex_(*(u32*)(g_gl+off+4*k)); } pktEnd(); return; }
  if(startsWith(c,"hkeytap ")){ const char *p=c+8; int vk=(int)parseF(&p), sc=(int)parseF(&p); pktBegin(); puts_("hkeytap ");   /* v103zy: hkeytap <vk> <scan> = one key tap on the HUMAN's keyboard (key thread) */
    if(vk>0 && vk<256 && sc>=0 && sc<256){ g_tapScan=sc; g_tapVk=vk; int_(vk); } else puts_("bad"); pktEnd(); return; }
  if(startsWith(c,"hkeys")){ long a=g_hk1, b=g_hkF1; g_hk1-=a; g_hkF1-=b; pktBegin(); puts_("hkeys "); int_((int)a); puts_(" "); int_((int)b);   /* v103zy: '1' / F1 presses since the last call */
    { u32 P=g_humanP, seat=0, root=0; if(P && !IsBadReadPtr((void*)P,0xB0) && *(u32*)P==0x8C44B0u){ u32 sq=*(u32*)(P+0x64), bd=*(u32*)(P+0x98); if(sq && sq!=bd){ seat=sq; root=vehRoot(sq); } }
      puts_(" seat "); hex_(seat); puts_(" root "); hex_(root); }   /* human's seat PCO + its vehicle root (seat == root: the human drives) */
    pktEnd(); return; }
  if(startsWith(c,"kitpick ")){ const char *p=c+8; int bi=(int)parseF(&p); int ms=(int)parseF(&p); pktBegin();   /* v104p */
    if(bi<0||bi>=g_nobj||!g_isAI[bi]||g_kind[bi]!=2||!(owned(bi)||extOn(bi))){ puts_("kitpick err bot"); pktEnd(); return; }
    if(ms<30) ms=30; if(ms>600) ms=600; u32 m0=*(u32*)(g_obj[bi]+0xE0); g_kpUntil[bi]=GetTickCount()+(u32)ms; if(!g_kpUntil[bi]) g_kpUntil[bi]=1; g_kpN++;
    puts_("kitpick ok "); int_(bi); puts_(" ms="); int_(ms); puts_(" maskbit25before="); int_((int)((m0>>25)&1)); puts_(" n="); int_((int)g_kpN); pktEnd(); return; }
  if(startsWith(c,"gkits")){ const char *p=c+5; float cx=parseF(&p), cz=parseF(&p), rr=parseF(&p); pktBegin(); kitList(cx,cz,rr); pktEnd(); return; }   /* v104p */
  if(startsWith(c,"alt ")){ const char *p=c+4; int bi=(int)parseF(&p); int ms=(int)parseF(&p); pktBegin();   /* v102: alt <i> <ms 30..600> = AltFire press (slot 23) */
    if(bi<0||bi>=g_nobj||!g_isAI[bi]||g_kind[bi]!=2||!(owned(bi)||extOn(bi))){ puts_("alt err bot"); pktEnd(); return; }
    if(ms<30) ms=30; if(ms>600) ms=600; g_altUntil[bi]=GetTickCount()+(u32)ms; if(!g_altUntil[bi]) g_altUntil[bi]=1; g_altN++;
    u32 bo=botBody(bi); puts_("alt ok "); int_(bi); puts_(" ms="); int_(ms); puts_(" cur="); int_((bo&&!IsBadReadPtr((void*)(bo+0x3E8),4))?*(int*)(bo+0x3E8):-1); pktEnd(); return; }
  if(startsWith(c,"ghrep ")){ const char *p=c+6; int bi=(int)parseF(&p); pktBegin(); if(bi<0||bi>=MAXOBJ){ puts_("ghrep err"); pktEnd(); return; }
    puts_("ghrep "); int_(bi); puts_(" active="); int_(g_ghUntil[bi]?1:0); puts_(" frames="); int_(g_ghFrames[bi]); puts_(" released_at="); flt_(g_ghRel[bi]); puts_(" why="); int_(g_ghWhy[bi]);
    puts_(" heatnow="); { u32 w=g_ghW[bi]; flt_((w && !IsBadReadPtr((void*)(w+0x268),4))?*(float*)(w+0x268):-1.0f); } puts_(" total="); int_((int)g_ghN); pktEnd(); return; }
  if(startsWith(c,"use ")){ const char *p=c+4; int bi=(int)parseF(&p); pktBegin();   /* v97: use <i> = the E key with the HUMAN's rules (REFERENCE 2.6) */
    /* exe 0x4AABB0 (Use): seated -> exit via the game's own Use (no AI branch there). On foot, bots normally take the AI branch ([GL+0x6C]=1:
       only the native agent's target vehicle, <= 15 m) - replicated here instead: the human branch 0x4AADCE..0x4AAE7E = cooldown 1 s on P+0xCC,
       firearm not busy (0x4F6FC0), 0x546340(pos, team, 3.0, 1) = nearest entry point closer than its own radius (MG 1.1 m), PCO team == own or 0,
       then GameLogic vt[0x6C] enterVehicle(P, obj, 0, 0) (which also tells the AI system), P+0xCC = now. Runs on the game thread. */
    typedef u32 (__attribute__((fastcall)) *FindFn)(u32,u32,float,int,u32*,int); typedef u8 (__attribute__((thiscall)) *B0)(void*);
    typedef u8 (__attribute__((thiscall)) *EnterFn)(void*,u32,u32,int,int); typedef u8 (__attribute__((thiscall)) *UseFn)(void*,u32,int);
    if(bi<0||bi>=g_nobj||!g_isAI[bi]||g_kind[bi]!=2){ puts_("use err bot"); pktEnd(); return; }
    if(!g_gl) glScan();   /* v102q: s7t12 spawn Sherman never boarded - bot6 got 'nogamelogic' 5x at match start (no impact yet) and gave up */
    if(!g_gl||IsBadReadPtr((void*)g_gl,0x70)||*(u32*)g_gl!=0x8D8DA8u){ puts_("use "); int_(bi); puts_(" err nogamelogic (no impact seen yet)"); pktEnd(); return; }
    u32 body=botBody(bi); u32 P=(body && !IsBadReadPtr((void*)(body+0x418),4))?*(u32*)(body+0x418):0;
    if(!P||IsBadReadPtr((void*)P,0xD0)||*(u32*)P!=0x8C44B0u){ puts_("use "); int_(bi); puts_(" err noplayer"); pktEnd(); return; }
    if(humanP(P)){ g_humGuard++; puts_("use "); int_(bi); puts_(" err human (stale body)"); pktEnd(); return; }   /* v105k: never moves a human */
    double now=*(double*)0x9A2160; float last=*(float*)(P+0xCC); u32 c64=*(u32*)(P+0x64), team=*(u32*)(P+0xAC);
    puts_("use "); int_(bi);
    if(now-(double)last<1.0){ puts_(" cooldown"); pktEnd(); return; }
    if(c64 && c64!=*(u32*)(P+0x98)){ ((UseFn)0x4AABB0)((void*)g_gl,P,0); u32 a64=*(u32*)(P+0x64);
      if(a64==*(u32*)(P+0x98)) g_bseat[bi]=0; puts_(a64==*(u32*)(P+0x98)?" exited":" exit refused"); puts_(" from "); hex_(c64); float *bp=(float*)(body+0xA4); puts_(" pos "); flt_(bp[0]); puts_(" "); flt_(bp[1]); puts_(" "); flt_(bp[2]); pktEnd(); return; }
    if(!((B0)0x4F6FC0)((void*)body)){ puts_(" busy"); pktEnd(); return; }
    if(!callable(body,0x34)){ puts_(" err body"); pktEnd(); return; }
    u32 pos=((Fn0)*(u32*)(*(u32*)body+0x34))((void*)body); u32 tmp=0, ent=0;
    { while(*p==' ') p++; u32 root=0; int gun=-1;   /* v102y: 'use <i> <root hex> <driver|gunner>' = enter that seat kind of that vehicle if it is free */
      if(p[0]=='0' && (p[1]=='x'||p[1]=='X')){ p+=2; while((*p>='0'&&*p<='9')||(*p>='a'&&*p<='f')||(*p>='A'&&*p<='F')){ char ch=*p++; root=root*16+(u32)(ch<='9'?ch-'0':(ch|32)-'a'+10); }
        while(*p==' ') p++; if(*p=='g') gun=1; else if(*p=='d') gun=0; }
      if(root && gun>=0 && pos && !IsBadReadPtr((void*)pos,12)){ int ns=0, no=0; float db=-1.0f; ent=seatEntry((float*)pos,root,gun,5.0f,&ns,&no,&db);
        puts_(gun?" want gunner":" want driver"); puts_(" seen "); int_(ns); puts_(" occ "); int_(no);
        if(ent){ puts_(" targeted d "); flt_(db); } else puts_(" untargeted"); } }
    if(!ent) ent=((FindFn)0x546340)(pos,team,3.0f,1,&tmp,0);
    /* v102n (static trace 2026-11-01 of 0x546340 and its 7 callers): the call above is the HUMAN E-key form (0x4AADF4: radius 3, mode 1 =
       accept an entry only when its distance from the body position is below the entry template's radius [tpl+0x1E4] (3.6 for ShermanEntry),
       occupied seats (pco-ifc vt[0x14]() true) go to *tmp, never returned). The game's own AI 'use' (0x4AADC7, taken when [GL+0x6C] and the
       player is AI) calls it with radius 15, mode 0 (distance <= radius, no template-radius test), tmp 0. Other filters for both: entry class
       = [0x8DCCBC], vehicle not destroyed (armor vt[0xC8]), PCO team == player team or 0. s7t10: 58 'noentry' 1-2 m (2D) from free seats ->
       retry with the AI form at 5 m (not 15: the bot must stand at the vehicle). */
    if(!ent){ ent=((FindFn)0x546340)(pos,team,5.0f,0,0,0); if(ent) puts_(" aiform"); }
    if(!ent){ puts_(" noentry");
      { u32 sc=*(u32*)0x97D764; float *pp=(pos && !IsBadReadPtr((void*)pos,12))?(float*)pos:0;   /* v102n: why - the entries within 6 m */
        if(pp && callable(sc,0x74) && callable(sc,0x38)){ u32 vec=((Fn0)*(u32*)(*(u32*)sc+0x74))((void*)sc);
          if(vec && !IsBadReadPtr((void*)vec,0x10)){ *(u32*)(vec+8)=*(u32*)(vec+4); float q3[3]={pp[0],pp[1],pp[2]}; u32 filt[2]={0x8EB844u,0x400u};
            ((QFn)*(u32*)(*(u32*)sc+0x38))((void*)sc,q3,6.0f,vec,filt); u32 *b=*(u32**)(vec+4), *e=*(u32**)(vec+8); int ne=0;
            if(b && e>=b && e-b<4096 && !IsBadReadPtr(b,(u32)((e-b)*4+4))) for(u32 *q=b; q<e && ne<12; q++){ u32 o=*q;   /* v102y: 12 (was 6) */
              if(!callable(o,0x8) || !callable(o,0x34) || IsBadReadPtr((void*)(o+0x4C),4)) continue; u32 t=*(u32*)(o+0x4C);
              if(!callable(t,0xC) || ((Fn0)*(u32*)(*(u32*)t+0xC))((void*)t)!=*(u32*)0x8DCCBC) continue;
              float *ep=(float*)((Fn0)*(u32*)(*(u32*)o+0x34))((void*)o); if(!ep || IsBadReadPtr(ep,12)) continue;
              float dx=ep[0]-pp[0], dy=ep[1]-pp[1], dz=ep[2]-pp[2];
              if(dx*dx+dy*dy+dz*dz<0.0025f) continue;   /* v102y: the caller's own entry (s7t23/24: always first, d 0.000, occ 1, no PCO name) */
              ne++;
              puts_(" E{d "); flt_(__builtin_sqrtf(dx*dx+dy*dy+dz*dz)); puts_(" p "); flt_(ep[0]); puts_(","); flt_(ep[1]); puts_(","); flt_(ep[2]); puts_(" dy "); flt_(dy);   /* v103zd: world pos */ puts_(" r "); flt_(IsBadReadPtr((void*)(t+0x1E4),4)?-1.0f:*(float*)(t+0x1E4));
              u32 ifc=((Fn1)*(u32*)(*(u32*)o+0x8))((void*)o,*(u32*)0x8DCBAC); u32 pe=0, occ=2, pt=99;
              if(ifc && callable(ifc-0x11C,0xDC)) pe=((Fn0)*(u32*)(*(u32*)(ifc-0x11C)+0xDC))((void*)(ifc-0x11C));
              if(pe && callable(pe,0x8)){ u32 qi=((Fn1)*(u32*)(*(u32*)pe+0x8))((void*)pe,*(u32*)0x8DCBC4); if(qi && callable(pe,0x14)) occ=((Fn0)*(u32*)(*(u32*)pe+0x14))((void*)pe)&0xFF;   /* v102o: vt[0x14] is called on pe itself (0x54644E: ecx = edi), the QI result is only tested - v102n called it on qi (garbage 'occ', game crash 3 s later) */
                u32 a1=((Fn0)0x406820)((void*)pe), a2=a1?((Fn0)0x508DE0)((void*)a1):0, a3=a2?((Fn0)0x406840)((void*)a2):0; if(a3 && callable(a3,0x74)) pt=((Fn0)*(u32*)(*(u32*)a3+0x74))((void*)a3); }
              puts_(" occ "); int_((int)occ); puts_(" team "); int_((int)pt);
              if(pe && !IsBadReadPtr((void*)pe,0x24)){   /* v102r (static 2026-11-01: ifc vt 0x8F85B8, vt[0x14] 0x7A2DE0 = byte [ifc+0xC]; set to 1 with [ifc+0x20] = the entering player at 0x548A19, cleared with it at 0x548468) */
                u32 oc=*(u32*)(pe+0x20); puts_(" occP "); hex_(oc);
                if(oc && !IsBadReadPtr((void*)oc,0xB0) && *(u32*)oc==0x8C44B0u){ puts_(" occTeam "); int_(*(int*)(oc+0xAC)); puts_(" occAI "); int_(*(u32*)(oc+0xA8)!=0);
                  u32 ob=*(u32*)(oc+0x98), oseat=*(u32*)(oc+0x64); int k=-1;
                  for(int j=0;j<g_nobj;j++){ if(!g_isAI[j]) continue; u32 so=g_aiSoldier[j], c3=(so && !IsBadReadPtr((void*)(so+0x3C),4)) ? *(u32*)(so+0x3C) : 0;
                    if(g_bseatBody[j]==ob || bodyOf(so)==ob || (c3 && (c3==oseat || c3==ob))){ k=j; break; } }   /* v102v: also [soldier+0x3C] = the seat PCO (driver) / the body */
                  puts_(" occBot "); int_(k); if(k>=0){ puts_(" kind "); int_(g_kind[k]); puts_(" bseat "); int_(g_bseat[k]); puts_(" perc "); int_(g_perc[k]?1:0); } if(k<0){ u32 a4=*(u32*)(oc+0xA4); puts_(" occA4 "); hex_(a4); if(a4 && !IsBadReadPtr((void*)a4,4)){ puts_(" vt "); hex_(*(u32*)a4); }
                    /* v102z (s7t25/26: the Priest gun seat held by an AI player no bot maps to): match by PLAYER - owner [body+0x418] of each AI's body
                       (bseat body, else bodyOf(soldier)); print the occupant's id [P+0x70], seat [P+0x64], body [P+0x98] and the AI it belongs to, or noAI */
                    puts_(" occId "); int_(*(int*)(oc+0x70)); puts_(" occSeat "); hex_(oseat); puts_(" occBody "); hex_(ob); int kp=-1;
                    for(int j=0;j<g_nobj;j++){ if(!g_isAI[j]) continue; u32 so=g_aiSoldier[j], bj=g_bseatBody[j]?g_bseatBody[j]:bodyOf(so);
                      u32 pj=(bj && !IsBadReadPtr((void*)(bj+0x418),4))?*(u32*)(bj+0x418):0; if(pj==oc){ kp=j; break; } }
                    if(kp>=0){ u32 so=g_aiSoldier[kp]; puts_(" occBotP "); int_(kp); puts_(" kind "); int_(g_kind[kp]); puts_(" sol "); hex_(so); puts_(" sol3C "); hex_((so && !IsBadReadPtr((void*)(so+0x3C),4))?*(u32*)(so+0x3C):0); puts_(" bseatBody "); hex_(g_bseatBody[kp]); }
                    else puts_(" occBotP noAI"); }
                  puts_(" occDead "); int_((ob && !IsBadReadPtr((void*)(ob+0x26D),1)) ? *(u8*)(ob+0x26D) : -1); } }   /* v102p: which class / function answers 'occupied' (s7t11: occ 1 on every entry, also of vehicles the brain lists empty) */ { char nm[40]; nm[0]=0; puts_(" pco "); if(pe && a_pcoName(pe,nm)) puts_(nm); else puts_("-"); } puts_("}"); }   /* v102y: name always printed ('-' = not a vehicle seat) */ } } } if(pos && !IsBadReadPtr((void*)pos,12)){ puts_(" pos "); flt_(((float*)pos)[0]); puts_(" "); flt_(((float*)pos)[1]); puts_(" "); flt_(((float*)pos)[2]); } puts_(" team "); int_((int)team); pktEnd(); return; }   /* v102m: where the 3 m entry search ran (s7t9: spawn Sherman never boarded) */
    u32 e2=callable(ent,0x48)?((Fn0)*(u32*)(*(u32*)ent+0x48))((void*)ent):0; u32 tid=*(u32*)0x8DCBE8;
    u32 cst=callable(e2,0x8)?((Fn1)*(u32*)(*(u32*)e2+0x8))((void*)e2,tid):0;
    u32 o=cst?((Fn0)0x508DE0)((void*)cst):0; u32 pco=o?((Fn0)0x406840)((void*)o):0;
    if(!pco||!callable(pco,0x74)){ puts_(" err nopco ent="); hex_(ent); pktEnd(); return; }
    u32 pt=((Fn0)*(u32*)(*(u32*)pco+0x74))((void*)pco);
    { char nm[48]; puts_(" pco "); hex_(pco); puts_(" '"); if(!IsBadReadPtr((void*)(pco+0x4C),4) && tplName(*(u32*)(pco+0x4C),nm,47)) puts_(nm); puts_("' team "); int_((int)pt); }
    if(pt!=team && pt!=0){ puts_(" wrongteam"); pktEnd(); return; }
    u8 ok=((EnterFn)*(u32*)(*(u32*)g_gl+0x6C))((void*)g_gl,P,cst,0,0);
    if(ok){ *(float*)(P+0xCC)=(float)now; g_bseat[bi]=1; g_bseatBody[bi]=body; }   /* v98; v99b body remembered */
    puts_(ok?" entered":" enter refused"); puts_(" seated="); int_(*(u32*)(P+0x64)!=*(u32*)(P+0x98)); pktEnd(); return; }
  if(startsWith(c,"sel ")){ const char *p=c+4; int bi=(int)parseF(&p); int n=(int)parseF(&p); pktBegin(); /* v81: item select via the game's own item event */
    /* exe facts (2026-10-28 15:30): input reader 0x4B7FC0 sends event 9+N for slot 13+N (value > 0.5) to body vt[0x98] = 0x4F8C40; for events
       0xA-0x11 that handler uses only the body (arg 2 unused): gates body+0x26D == 0, (anim flags of body+0x2C0) & 2 == 0 (0x613440),
       0x4F6FC0(body), body+0x594 == 0, then enableItem = body vt[0xDC](N) (N=4: + ExpPack check, handler code). Called here on the game
       thread (poll runs inside the setInput hook) - no input slot, no key edge, no 4-slot ctlx limit. */
    /* v105i: + n 9 (key 9 = the parachute). FACTS: [V bf42brain.log 11:05:08] every para_step 'sel i 9' got 'sel err args' (n was 1..8) - all
       chutes so far were the native AI's (0x74414C); [V static 0x4F8C40] event 0x12 (key 9): body+0x26D == 0 and 0x7EB7E0(body+0x2C0) == [tpl+0x294]
       (the falling animation) -> 0x4F73B0(body, 1) = open the parachute; arg 2 unused. The reply adds 'fall=1|0' (that animation test) for n 9. */
    if(bi<0||bi>=g_nobj||!g_isAI[bi]||n<1||n>9){ puts_("sel err args"); pktEnd(); return; }
    { u32 body=bodyOf(g_aiSoldier[bi]); if(!body || IsBadReadPtr((void*)(body+0x26C),0x330)){ puts_("sel "); int_(bi); puts_(" err nobody"); pktEnd(); return; }
      int ax=-1; u32 af=animFlags(body,&ax);
      puts_("sel "); int_(bi); puts_(" "); int_(n); puts_(" cur="); int_(*(int*)(body+0x3E8)); puts_(" b26d="); int_(*(u8*)(body+0x26D));
      puts_(" anim="); int_(ax); puts_(" aflags="); hex_(af); puts_(" lock594="); hex_(*(u32*)(body+0x594));
      if(n==9){ u32 tp=*(u32*)(body+0x4C); int fa=-1; if(tp && !IsBadReadPtr((void*)(tp+0x294),4)) fa=(((Fn0)0x7EB7E0)((void*)(body+0x2C0))==*(u32*)(tp+0x294))?1:0; puts_(" fall="); int_(fa); }
      { u32 *vt=*(u32**)body; ((EvFn)vt[0x98/4])((void*)body, 9+n, 0); }
      if(n==9){ puts_(" chute="); int_((*(unsigned short*)(body+0x416)&0x10)?1:0); }   /* v105i [V static 0x4F73B0]: open = bit 0x10 of the word body+0x416 */
      puts_(" after="); int_(*(int*)(body+0x3E8)); g_selN++; }
    pktEnd(); return; }
  if(startsWith(c,"seat ")){ const char *p=c+5; int bi=(int)parseF(&p); int n=(int)parseF(&p); pktBegin();
    /* v105h SEAT (USER 2026-11-24: 'switch seats without having to dismount' + 'its the number keys, 1-8, not the F keys'). FACTS [V static BF1942.exe]:
       0x4B6A30 (each player, each server frame) passes the applied input record to GameLogic 0x4AAEE0 (call 0x4B6B76) - also for AI players (its Use
       branch 0x4AABB0 has the AI case). There, SEATED (0x4AB187: [P+0x98] != P->vt[0x38]()), MenuSelect1-9 (slots 14-22, isPressed 0x407D60 = mask bit +
       value > 0.5; Land.con keys 1-6) pick position index N-1 (0x4AB3C5..0x4AB4A8); then: veh = 0x406840(0x508DE0(controlled)), cur = 0x406840(controlled);
       cur->vt[0x2C]() == index -> nothing; cur->vt[0x44]() = allowed list (empty = any); veh->vt[0x40]() = position map, find 0x63C8A0; seat->vt[0x14]()
       = occupied -> nothing (a human asking an AI occupant goes to [0xA897D4]->vt[0x3C]); free -> P+0xCC = 0, GameLogic->vt[0x70](P, 0) = exit (the E
       key's exit call too, 0x4AAC1E), P+0xCC = 0, GameLogic->vt[0x6C](P, 0x406820(seat), 0, 0) = enter - in one frame, no walking. This command runs that
       sequence on the game thread: 'seat <i> <key 1-9>' (0 = list only). Reply: current key, every position 'key:free|occ:<seat template>', then
       same / notallowed / nopos / occupied / exit refused / switched now <key> / enter refused (seated 0 = on foot beside the vehicle). */
    typedef u8 (__attribute__((thiscall)) *GlEnter)(void*,u32,u32,int,int); typedef u8 (__attribute__((thiscall)) *GlExit)(void*,u32,int);
    if(bi<0||bi>=g_nobj||!g_isAI[bi]||g_kind[bi]!=2||n<0||n>9){ puts_("seat err args"); pktEnd(); return; }
    if(!g_gl) glScan();
    if(!g_gl||IsBadReadPtr((void*)g_gl,0x70)||*(u32*)g_gl!=0x8D8DA8u){ puts_("seat "); int_(bi); puts_(" err nogamelogic"); pktEnd(); return; }
    u32 body=botBody(bi); u32 P=(body && !IsBadReadPtr((void*)(body+0x418),4))?*(u32*)(body+0x418):0;
    if(!P||IsBadReadPtr((void*)P,0xD0)||*(u32*)P!=0x8C44B0u){ puts_("seat "); int_(bi); puts_(" err noplayer"); pktEnd(); return; }
    if(humanP(P)){ g_humGuard++; puts_("seat "); int_(bi); puts_(" err human (stale body)"); pktEnd(); return; }   /* v105k: never moves a human */
    puts_("seat "); int_(bi); puts_(" key "); int_(n);
    if(!callable(P,0x38)){ puts_(" err novt"); pktEnd(); return; }
    u32 ctl=((Fn0)*(u32*)(*(u32*)P+0x38))((void*)P);
    if(!ctl || ctl==*(u32*)(P+0x98)){ puts_(" err onfoot"); pktEnd(); return; }
    if(IsBadReadPtr((void*)ctl,0xF0) || !callable(ctl,0x8)){ puts_(" err ctl"); pktEnd(); return; }
    u32 a=((Fn0)0x508DE0)((void*)ctl); u32 veh=callable(a,0x8)?((Fn0)0x406840)((void*)a):0, cur=((Fn0)0x406840)((void*)ctl);
    if(!callable(veh,0x40)||!callable(cur,0x44)){ puts_(" err nopco"); pktEnd(); return; }
    int ci=(int)((Fn0)*(u32*)(*(u32*)cur+0x2C))((void*)cur); puts_(" cur "); int_(ci+1);
    u32 map=((Fn0)*(u32*)(*(u32*)veh+0x40))((void*)veh); puts_(" seats");
    for(int q=0;q<9;q++){ u32 pe=seatMapFind(map,q); if(!pe) continue; int oc=callable(pe,0x14)?(int)(((Fn0)*(u32*)(*(u32*)pe+0x14))((void*)pe)&0xFF):-1;
      char nm[40]; nm[0]=0; u32 ob=callable(pe,0x8)?((Fn0)0x406820)((void*)pe):0;
      puts_(" "); int_(q+1); puts_(oc==1?":occ:":oc==0?":free:":":?:"); if(ob && a_pcoName(ob,nm)) puts_(nm); else puts_("-"); }
    if(n==0){ pktEnd(); return; }
    int idx=n-1; if(idx==ci){ puts_(" same"); pktEnd(); return; }
    { u32 L=((Fn0)*(u32*)(*(u32*)cur+0x44))((void*)cur); if(L && !IsBadReadPtr((void*)L,0xC)){ u32 *b=*(u32**)(L+4), *e=*(u32**)(L+8);
        if(b && e>b && e-b<64 && !IsBadReadPtr(b,(u32)((e-b)*4))){ int okk=0; for(u32 *q=b;q<e;q++) if((int)*q==idx) okk=1; if(!okk){ puts_(" notallowed"); pktEnd(); return; } } } }
    u32 pe=seatMapFind(map,idx); if(!pe){ puts_(" nopos"); pktEnd(); return; }
    if(!callable(pe,0x14)||!callable(pe,0x8)){ puts_(" err seat"); pktEnd(); return; }
    if(((Fn0)*(u32*)(*(u32*)pe+0x14))((void*)pe)&0xFF){ puts_(" occupied"); pktEnd(); return; }
    u32 ob=((Fn0)0x406820)((void*)pe); if(!ob){ puts_(" err noobj"); pktEnd(); return; }
    *(float*)(P+0xCC)=0.0f; u8 ex=((GlExit)*(u32*)(*(u32*)g_gl+0x70))((void*)g_gl,P,0); *(float*)(P+0xCC)=0.0f;
    if(!ex || *(u32*)(P+0x64)!=*(u32*)(P+0x98)){ puts_(" exit refused"); pktEnd(); return; }
    u8 ok=((GlEnter)*(u32*)(*(u32*)g_gl+0x6C))((void*)g_gl,P,ob,0,0); int seated=*(u32*)(P+0x64)!=*(u32*)(P+0x98);
    if(!seated){ g_bseat[bi]=0; puts_(" enter refused seated 0"); pktEnd(); return; }
    g_bseat[bi]=1; g_bseatBody[bi]=body; g_seatN++;
    { u32 c2=callable(P,0x38)?((Fn0)*(u32*)(*(u32*)P+0x38))((void*)P):0; u32 k2=callable(c2,0x8)?((Fn0)0x406840)((void*)c2):0;
      puts_(ok?" switched now ":" switched(ret0) now "); int_(callable(k2,0x2C)?(int)((Fn0)*(u32*)(*(u32*)k2+0x2C))((void*)k2)+1:-1); }
    pktEnd(); return; }
  if(startsWith(c,"botrep ")){ const char *p=c+7; int bi=(int)parseF(&p); pktBegin(); /* v52: per-bot counters since last botrep */
    if(bi<0||bi>=g_nobj){ puts_("botrep err"); pktEnd(); return; } puts_("botrep "); int_(bi); puts_(" ext="); int_(extOn(bi)); puts_(" kind="); int_(g_kind[bi]);
    puts_(" planCalls="); int_((int)g_bCalls[bi]); puts_(" skips="); int_((int)g_bSkips[bi]); puts_(" infCtl="); int_((int)g_bInf[bi]);
    puts_(" aiSetInput="); int_((int)g_bSet[bi]); puts_(" lastRet="); hex_(g_bSetRa[bi]); puts_(" lastIdx="); int_((int)g_bSetIdx[bi]);
    { int am; puts_(" weap="); hex_(g_weap[bi]); puts_(" mag="); if(magAmmo(bi,&am)) int_(am); else puts_("?"); }
    { float *in=(float*)g_obj[bi]; puts_(" thr="); flt_(in[3]); puts_(" look="); flt_(in[4]); puts_(" lookY="); flt_(in[5]); puts_(" fire="); flt_(in[8]); puts_(" mask="); hex_(*(u32*)(g_obj[bi]+0xE0)); }
    { u32 body=g_aiSoldier[bi]?bodyOf(g_aiSoldier[bi]):0; if(body && !IsBadReadPtr((void*)(body+0x26C),0x80)){ int ax=-1; u32 af=animFlags(body,&ax); u32 t=*(u32*)(body+0x4C); /* v81 (B3) */
        puts_(" b26d="); int_(*(u8*)(body+0x26D)); puts_(" anim="); int_(ax); puts_(" aflags="); hex_(af);
        if(t && !IsBadReadPtr((void*)(t+0x344),12)){ puts_(" vehAnim="); int_(*(int*)(t+0x344)); puts_("/"); int_(*(int*)(t+0x348)); puts_("/"); int_(*(int*)(t+0x34C)); } } }
    g_bCalls[bi]=g_bSkips[bi]=g_bInf[bi]=g_bSet[bi]=0; pktEnd(); return; }
  if(startsWith(c,"planrep")){ pktBegin(); puts_("planrep pLink="); int_((int)g_pLink); puts_(" mode="); int_(g_nplan); puts_(" calls="); int_((int)g_pCalls); puts_(" skips="); int_((int)g_pSkips);
    puts_(" xLinked="); int_((int)g_pM1); puts_(" a38Linked="); int_((int)g_pM2); puts_(" weapCalls="); int_((int)g_weapCalls); puts_(" weapLinked="); int_((int)g_weapLinked); g_weapCalls=g_weapLinked=0; puts_(" | ret"); for(int i=0;i<8&&g_pRaN[i];i++){ puts_(" "); hex_(g_pRa[i]); puts_(":"); int_((int)g_pRaN[i]); }
    puts_(" | Xvt"); for(int i=0;i<8&&g_pXvN[i];i++){ puts_(" "); hex_(g_pXv[i]); puts_(":"); int_((int)g_pXvN[i]); }
    puts_(" | type"); for(int i=0;i<24&&g_pTyN[i];i++){ puts_(" "); int_((int)g_pTy[i]); puts_(":"); int_((int)g_pTyN[i]); }
    g_pCalls=g_pSkips=g_pM1=g_pM2=0; for(int i=0;i<8;i++) g_pRa[i]=g_pRaN[i]=g_pXv[i]=g_pXvN[i]=0; for(int i=0;i<24;i++) g_pTy[i]=g_pTyN[i]=0; pktEnd(); return; }
  if(startsWith(c,"auto ")){ g_autoCover = c[5]=='1'; if(!g_autoCover) for(int i=0;i<g_nobj;i++) g_cv[i].st=0;
    pktBegin(); puts_("auto "); int_(g_autoCover); pktEnd(); puts_("BRIDGE: auto cover "); puts_(g_autoCover?"ON":"OFF"); flush_(); return; }
  pktBegin(); puts_("err unknown command"); pktEnd(); }
/* v60: STUCK investigation 2026-10-26 (co-op Berlin): every snapshot position froze (21/21 infantry moved 0.00-0.08 m in 2 s) while the user saw
   the bots moving normally; lowwatch saw 1 soldier change in 40 s of combat. g_aiSoldier is only refreshed in onInfPost (runs only inside native
   movement actions) and onCond. Refresh it authoritatively every snapshot tick from the bot's perception object (vt 0x936690, VERIFIED v51):
   owner = realOf(resolveHandle(B->vt[0xCC](B))) - the same lookup onCond uses. Only for infantry, only while *(B+4) == this bot's input object,
   only to an object that passes soldierMat() (soldier vtable). Each change is logged as RELINK (max 300 lines) and counted per bot (B line field 18). */
static u32 g_relinkN[MAXOBJ], g_relinkLog;
/* v103v SPAWN DIAGNOSTIC (USER 2026-11-04: find why AI spawn in the water off the ship spawn points - do it properly). FACTS [V static BF1942.exe]:
   GameLogic vtable 0x8D8DA8 slot 0x148 (0x8D8EF0) = 0x4ADBA0 spawnPlayer (AI, or [gl+0x58] == 1); the spawn point = 0x485E20 (random valid
   point of the selected group; validity 0x4A1900: combat area, max height [sp+0x210], (AI)EnterOnSpawn vehicle within 15 m); the soldier is
   created at that point's matrix position (0x48D2C0) and lifted 1 m (0x4AE3B2) - the same for AI and players. SPAWNY (v103p): the AI soldier
   is at the water already at the DLL's first sight. So something moves it between. The hook logs each spawn's position right after 0x4ADBA0
   returns and, for an AI spawn, puts DR0 on that soldier's matrix x for 2.5 s: SPAWNTRACE = position changes > 0.5 m, SPAWNWATCH = every
   writer EIP (count) + call chains (as 'watchrep': setTransform 0x4A25F0 callers exact, other writers heuristic .text stack values). Max 12. */
static u32 g_spwP, g_spwSeat, g_spwB98;   /* v103w SEATWATCH: the watched player's [P+0x64] controlled object / [P+0x98] body (changes logged) */
/* v103w SEATWATCH (USER 2026-11-05 s8t14: the destroyers never moved). FACT [V s8t14 bf42brain.log + DLL ROSTER]: every destroyer driver (both
   teams) and the Shokaku driver left the seat within ~1 s; ids 208 / 205 / 219 were next seen ALIVE on their own carrier 270-400 m away (no
   SPAWNHOOK; the second spawn path 0x4B0C40 is not hooked). Cause [U]. The brain sends 'seatwatch <bot>' for its first 3 ship-driver seatings:
   the same DR0 watch as SPAWNWATCH on that soldier's matrix x for 2.5 s + SPAWNTRACE moves + SEATCHG when [P+0x64] / [P+0x98] change. */
static void armSpw(u32 P,u32 body,float *m,const char *tag){ int tp0=g_toPkt; g_toPkt=0;
  g_spwBody=body; g_spwM=m; g_spwT0=GetTickCount(); g_spwLast=0; g_spwId=*(int*)(P+0x70); g_spwX=m[12]; g_spwY=m[13]; g_spwZ=m[14];
  g_spwP=P; g_spwSeat=*(u32*)(P+0x64); g_spwB98=*(u32*)(P+0x98);
  for(int k=0;k<8;k++){ g_wAddr[k]=g_wCnt[k]=0; g_cnN[k]=0; } g_watchRW=0; g_watchAddr=(u32)&m[12]; g_armReq=1;
  puts_(tag); puts_(" armed id "); int_(g_spwId); puts_(" on "); hex_(g_watchAddr); puts_(" seat "); hex_(g_spwSeat); puts_(" body "); hex_(g_spwB98);
  puts_(" pos "); flt_(m[12]); puts_(" "); flt_(m[13]); puts_(" "); flt_(m[14]); flush_(); g_toPkt=tp0; }
typedef u8 (__attribute__((thiscall)) *SpawnFn)(void*, u32);
static int stackRets(u32 *sp, u32 *out, int mx){ int ns=0; for(int i=0;i<96 && ns<mx;i++){ if(IsBadReadPtr(sp+i,4)) break; u32 v=sp[i];   /* v103zd: return-address-like words */
    if(v>0x401005 && v<0x8C3000 && !IsBadReadPtr((void*)(v-6),6) && (*(u8*)(v-5)==0xE8 || *(u8*)(v-6)==0xFF || *(u8*)(v-3)==0xFF || *(u8*)(v-2)==0xFF)) out[ns++]=v; } return ns; }
static u32 g_spRa, g_spSt[8]; static int g_spNs;   /* v103zd: caller of the current spawnPlayer call (set in spawnHook) */
static void onSpawned(u32 P, u8 r){
  if(!P || IsBadReadPtr((void*)P,0xC8) || *(u32*)P!=0x8C44B0u) return;
  u32 pv=*(u32*)P; u8 ai=0; if(inText(*(u32*)(pv+0x58))) ai=((u8 (__attribute__((thiscall)) *)(void*))*(u32*)(pv+0x58))((void*)P);
  u32 body=*(u32*)(P+0x98); float *m=0;
  if(body && !IsBadReadPtr((void*)body,0x420) && *(u32*)body==0x8EB128u){ u32 bv=*(u32*)body; if(inText(*(u32*)(bv+0x3C))) m=((float *(__attribute__((thiscall)) *)(void*))*(u32*)(bv+0x3C))((void*)body); }
  if(m && IsBadReadPtr(m,64)) m=0;
  static u32 nlog; int tp0=g_toPkt; g_toPkt=0;
  if(nlog++<400){ puts_("SPAWNHOOK id "); int_(*(int*)(P+0x70)); puts_(" team "); int_(*(int*)(P+0xAC)); puts_(" ai "); int_(ai); puts_(" ok "); int_(r); puts_(" kit "); int_(*(int*)(P+0xB0));
    puts_(" seated "); int_(*(u32*)(P+0x64)!=*(u32*)(P+0x98)); puts_(" body "); hex_(body);
    if(m){ puts_(" pos "); flt_(m[12]); puts_(" "); flt_(m[13]); puts_(" "); flt_(m[14]); }
    puts_(" from "); hex_(g_spRa); puts_(" stack"); for(int i=0;i<g_spNs;i++){ puts_(" "); hex_(g_spSt[i]); }   /* v103zd: who spawns AI (s8t19: 0 respawns all round) */
    flush_(); }
#ifdef BF42AI_DEV
  if(ai && r && m && !g_spwBody && !g_watchAddr && g_spwN<3){   /* v105q: dev builds only (DR0 watch) */
    g_spwN++; armSpw(P,body,m,"SPAWNWATCH"); }
#endif
  g_toPkt=tp0; }
/* v103zf BRAIN-CHOSEN SPAWN (USER 2026-11-05: 'Respawn delay: the game's normal wave timer - yes'; spawn point: 'brains choosing ...').
   FACTS [V static BF1942.exe]: spawnPlayer 0x4ADBA0 reads [P+0xC4] = spawn GROUP id -> 0x484960 (returns [0x97D760], the spawn manager)
   -> 0x4858B0 (thiscall mgr, id; std::map at mgr+0x54) = group; [group+0] must equal the team [P+0xAC]; 0x484BC0 (thiscall group, isAI)
   = group usable; 0x485E20 (thiscall group, isAI; called at 0x4ADD23 'E8 F8 80 FD FF') = a random valid spawn point of the group.
   The game logic 0x4B1320 calls spawnPlayer when [P+0xC4] != 0, [P+0xA9] == 0, [P+0xC0] <= 0 and the wave allows (s8t22: AI respawned).
   DLL: 'spawnpref <row> <id> <x> <y> <z>' (id 0 = keep the group) -> at the spawn [P+0xC4] = id if that group exists, is the bot's team's and
   usable; the pick call at 0x4ADD23 samples up to SP_SAMPLES valid points and keeps the one nearest (x, z) whose position is known.
   Point positions are LEARNED: each spawn's body position - 1 m (the spawn lifts the soldier 1 m, 0x4AE3B2) for the point the pick returned. */
typedef u32 (__attribute__((thiscall)) *GrpFn)(void*, u32); typedef u8 (__attribute__((thiscall)) *GrpOkFn)(void*, u32); typedef u32 (__attribute__((thiscall)) *PickFn)(void*, u32);
#define SP_MAX 384
#define SP_SAMPLES 8
static u32 g_spPt[SP_MAX], g_spGrp[SP_MAX]; static int g_spId[SP_MAX]; static float g_spX[SP_MAX], g_spY[SP_MAX], g_spZ[SP_MAX]; static int g_spN;
static int g_prefId[MAXOBJ]; static float g_prefX[MAXOBJ], g_prefZ[MAXOBJ]; static u32 g_prefT[MAXOBJ];
static u8 g_holdOn[MAXOBJ]; static u32 g_spHeld, g_spHeldRows, g_holdLog;   /* v105l SPAWN HOLD (note at spawnHook) */
static u32 g_spCurP, g_spLastPt, g_spLastGrp; static int g_spTgtOn; static float g_spTx, g_spTz; static u32 g_spLog;
static u32 spGroup(int id){ u32 mgr=*(u32*)0x97D760; if(!mgr || IsBadReadPtr((void*)mgr,0x60) || id<=0) return 0; u32 g=((GrpFn)0x4858B0)((void*)mgr,(u32)id); return (g && !IsBadReadPtr((void*)g,0x48)) ? g : 0; }
static int spKnown(u32 pt){ for(int i=0;i<g_spN;i++) if(g_spPt[i]==pt) return i; return -1; }
static u32 __attribute__((thiscall)) spPick(void *grp, u32 ai){
  u32 r=((PickFn)0x485E20)(grp,ai);
  if(g_spTgtOn && r){ u32 best=r; float bd=1e30f; int bk=spKnown(r); if(bk>=0){ float dx=g_spX[bk]-g_spTx, dz=g_spZ[bk]-g_spTz; bd=dx*dx+dz*dz; }
    for(int k=1;k<SP_SAMPLES;k++){ u32 c=((PickFn)0x485E20)(grp,ai); if(!c) continue; int ck=spKnown(c); if(ck<0) continue;
      float dx=g_spX[ck]-g_spTx, dz=g_spZ[ck]-g_spTz, d=dx*dx+dz*dz; if(d<bd){ bd=d; best=c; } }
    if(g_spLog++<40){ int tp0=g_toPkt; g_toPkt=0; puts_("SPAWNPICK group "); hex_((u32)grp); puts_(" point "); hex_(best); puts_(bd<1e29f?" known, ":" unknown, "); puts_("dist to target "); flt_(bd<1e29f?__builtin_sqrtf(bd):-1.0f); flush_(); g_toPkt=tp0; }
    r=best; }
  g_spLastPt=r; g_spLastGrp=(u32)grp; return r; }
/* v103zg CHAT NOTICE (USER 2026-11-05: on-screen notices - 'maybe have a bot use the chat function in Coop/MP to send the messages and
   updates'). FACTS [V static BF1942.exe]: console command 'sayAll' = static object 0x9611E0 (vt 0x8C69A0, built 0x416BE0 from 0x8398A0);
   its execute (vt slot 0x48, 0x416CD0) calls 0x6AC4F0 (this = [[0x971EAC]+0x128] = the chat UI, std::string by value) -> 0x6AC120 (submit)
   which, for the local echo, formats 'Name: text' and calls 0x6A8E10 (this = chat UI; std::basic_string<unsigned short> BY VALUE (0x1C bytes),
   sender player (0 in the echo; else vt[0x44] read), team [P+0xAC]; ret 0x24). Wide string ctor from const u16* = IAT [0x8C30D8], copy ctor
   [0x8C3170], dtor [0x8C3178] (BFCPRT.dll). 'chat <row> <text>' shows '<row's bot name>: <text>' (row -1: 'Brain: <text>') in the local chat
   with that team's colour - the human sees it; nothing is sent over the network. */
u8 g_chWs[0x40]; u32 g_chUI, g_chSender, g_chTeam; static u32 g_chatN;   /* non-static: referenced from chatCall asm */
__attribute__((naked)) static void chatCall(void){ __asm__ volatile(
  "pushl %ebx\n\t" "pushl %esi\n\t" "pushl %edi\n\t" "pushl %ebp\n\t"
  "pushl _g_chTeam\n\t" "pushl _g_chSender\n\t"
  "subl $0x1c,%esp\n\t" "movl %esp,%ecx\n\t" "pushl $_g_chWs\n\t" "call *0x8C3170\n\t"   /* copy-construct the by-value argument in place */
  "movl _g_chUI,%ecx\n\t" "movl $0x6A8E10,%eax\n\t" "call *%eax\n\t"                       /* callee pops 0x24 */
  "popl %ebp\n\t" "popl %edi\n\t" "popl %esi\n\t" "popl %ebx\n\t" "ret\n\t"); }
typedef void (__attribute__((thiscall)) *WsCtorFn)(void*, const unsigned short*); typedef void (__attribute__((thiscall)) *WsDtorFn)(void*);
/* v103zt RADIO (USER 2026-11-08: bots use the radio commands to match the map situation; the player's radio commands are picked up by the AI).
   [V static BF1942.exe, s8t76 analysis]: game event type 58 = radio message (vtable 0x8D85BC; fields +0xC msg id u16, +0xE team flag, +0xF sender
   player id), client handler 0x48E350 case 16: team flag + same team -> 0x6D3400 (team radio, ids 1..59), else distance check -> 0x6D2790 (local,
   ids 29..54); ids from the jump tables 0x6D3190 / 0x6D402C+0x6D3FD4 (REFERENCE). The SERVER broadcast = (GameLogic+0x144)->vt[0x180] = 0x48A430
   (thiscall, args sender player id, msg id, team flag; ret 0xC): sends the event to every client connection (team / distance filter) and to the
   native AI (0xA89748 -> 0x71F1E0). GameLogic = g_gl (vt 0x8D8DA8, the same object). 'radio <row> <msg> <team>' sends for bot row (player id =
   [P+0x70]); a hook at 0x48A430 entry (83 EC 20 8B 44 24 24) records every radio (sender id, msg, flag) -> 'radios <seq>'. */
#define RADMAX 128
static u32 g_radN, g_radT[RADMAX], g_radId[RADMAX], g_radMsg[RADMAX], g_radFl[RADMAX], g_radSent, g_radFail; u32 g_retRad=0x48A437;
void onRadio(u32 self, u32 *args){ int k=(int)(g_radN%RADMAX); g_radT[k]=GetTickCount(); g_radId[k]=args[0]; g_radMsg[k]=args[1]&0xFFFF; g_radFl[k]=args[2]&0xFF; g_radN++; }
__attribute__((naked)) void radStub(void){ __asm__ volatile(
  "pushal\n\t" "leal 0x24(%esp),%eax\n\t" "pushl %eax\n\t" "pushl %ecx\n\t" "call _onRadio\n\t" "addl $8,%esp\n\t" "popal\n\t"
  "subl $0x20,%esp\n\t" "movl 0x24(%esp),%eax\n\t" "jmp *_g_retRad\n\t"); }
typedef void (__attribute__((thiscall)) *RadioFn)(void*, u32, u32, u32);
/* v103zx RADIO ON THE LOCAL SCREEN (USER s8t85: 'I did not see a single radio message in game' although 143 were sent).
   FACT [V static BF1942.exe]: the client handler (0x48E350 case 16, 0x48EBD0) finds the SENDER through the connection table (0x4891E0, player id
   byte [ev+0xF]) and drops the event when it is not found (je 0x48EC84) - AI bots have no network connection, so their radio never shows. The
   display calls take the sender PLAYER: team radio 0x6D3400 and local radio 0x6D2790, both thiscall(this = [[0xA5F1A8]+0x2C], player, msg id), ret 8;
   the handler shows team radio when [ev+0xE] != 0 and the local player's team [lp+0xAC] equals the sender's, else local radio when the sender
   (P->vt38()->vt34() = position vec3) is within [0x8D8438] = 70.0 m of the local player (0x48A3B0); local player = [0x97D76C]->vt20(); the HUD
   must exist ([0x973AB8] != 0). radioLocal() does the same for a bot's message right after the network send. */
typedef void (__attribute__((thiscall)) *RadShowFn)(void*, u32, u32); static u32 g_radShown, g_radShowFail;
static float *plPos(u32 P){ if(!P || IsBadReadPtr((void*)P,0xC8)) return 0; u32 v=*(u32*)P; if(IsBadReadPtr((void*)(v+0x38),4) || !inText(*(u32*)(v+0x38))) return 0;
  u32 o=((u32 (__attribute__((thiscall)) *)(void*))*(u32*)(v+0x38))((void*)P); if(!o || IsBadReadPtr((void*)o,8)) return 0; u32 ov=*(u32*)o;
  if(IsBadReadPtr((void*)(ov+0x34),4) || !inText(*(u32*)(ov+0x34))) return 0;
  float *p=((float *(__attribute__((thiscall)) *)(void*))*(u32*)(ov+0x34))((void*)o); return (p && !IsBadReadPtr(p,12)) ? p : 0; }
static void radioLocal(u32 P, int msg, int fl){
  u32 mgr=*(u32*)0x97D76C, ui0=*(u32*)0xA5F1A8; int tp0=g_toPkt; g_toPkt=0;
  if(!mgr || IsBadReadPtr((void*)mgr,4) || !*(u32*)0x973AB8 || !ui0 || IsBadReadPtr((void*)(ui0+0x2C),4) || !*(u32*)(ui0+0x2C) || !inText(*(u32*)(*(u32*)mgr+0x20))){
    if(g_radShowFail++<10){ puts_("RADIOSHOW no HUD (mgr "); hex_(mgr); puts_(" ui "); hex_(ui0); puts_(")"); flush_(); } g_toPkt=tp0; return; }
  u32 lp=((u32 (__attribute__((thiscall)) *)(void*))*(u32*)(*(u32*)mgr+0x20))((void*)mgr);
  if(!lp || lp==P || IsBadReadPtr((void*)lp,0xC8)){ g_toPkt=tp0; return; }
  u32 ui=*(u32*)(ui0+0x2C); int shown=0;
  if(fl){ if(*(int*)(lp+0xAC)==*(int*)(P+0xAC)){ ((RadShowFn)0x6D3400)((void*)ui,P,(u32)msg); shown=1; } }
  else { float *a=plPos(P), *b=plPos(lp); if(a && b){ float dx=a[0]-b[0], dy=a[1]-b[1], dz=a[2]-b[2]; if(dx*dx+dy*dy+dz*dz <= (*(float*)0x8D8438)*(*(float*)0x8D8438)){ ((RadShowFn)0x6D2790)((void*)ui,P,(u32)msg); shown=1; } } }
  if(shown && g_radShown++<30){ puts_("RADIOSHOW msg "); int_(msg); puts_(fl?" team":" local"); puts_(" from id "); int_(*(int*)(P+0x70)); flush_(); }
  g_toPkt=tp0; }
static void glScan(void);
static void cmdRadio(const char *p){ int row=(int)parseF(&p); int msg=(int)parseF(&p); int fl=(int)parseF(&p);
  int tp0=g_toPkt; g_toPkt=0;
  if(!g_gl) glScan();
  u32 P=(row>=0 && row<g_nobj && g_isAI[row]) ? g_rowP[row] : 0;
  if(!g_gl || !P || IsBadReadPtr((void*)P,0xC8) || *(u32*)P!=0x8C44B0u || msg<1 || msg>59){ if(g_radFail++<20){ puts_("RADIO fail row "); int_(row); puts_(" gl "); hex_(g_gl); puts_(" P "); hex_(P); flush_(); } g_toPkt=tp0; return; }
  u32 id=*(u32*)(P+0x70); ((RadioFn)0x48A430)((void*)(g_gl+0x144), id, (u32)msg, (u32)(fl?1:0)); g_radSent++;
  radioLocal(P,msg,fl);   /* v103zx: the local player's own screen (the network path drops AI senders) */
  if(g_radSent<=30){ puts_("RADIO sent row "); int_(row); puts_(" id "); int_((int)id); puts_(" msg "); int_(msg); puts_(" team "); int_(fl); flush_(); }
  g_toPkt=tp0; }
static void cmdRadios(const char *p){ u32 from=(u32)parseF(&p); if(g_radN>RADMAX && from<g_radN-RADMAX) from=g_radN-RADMAX;
  pktBegin(); puts_("radios "); int_((int)g_radN); for(u32 q=from;q<g_radN;q++){ int k=(int)(q%RADMAX); puts_(" "); int_((int)q); puts_(","); int_((int)g_radT[k]); puts_(","); int_((int)g_radId[k]); puts_(","); int_((int)g_radMsg[k]); puts_(","); int_((int)g_radFl[k]); } pktEnd(); }
static void cmdChat(const char *p){ int row=(int)parseF(&p); while(*p==' ') p++;
  u32 root=*(u32*)0x971EAC; u32 ui=(root && !IsBadReadPtr((void*)root,0x130)) ? *(u32*)(root+0x128) : 0;
  int tp0=g_toPkt; g_toPkt=0;
  /* v103zh: s8t25 FACT: ui 0x048989C0 found but refused - its vtable is not in BF1942.exe's .rdata (a UI module's) -> readable object + vtable only */
  if(!ui || IsBadReadPtr((void*)ui,0x474) || IsBadReadPtr((void*)*(u32*)ui,0x60)){ if(g_chatN++<10){ puts_("CHAT no chat UI ("); hex_(ui); puts_(")"); flush_(); } g_toPkt=tp0; return; }
  { static int vlog; if(!vlog++){ puts_("CHAT ui "); hex_(ui); puts_(" vt "); hex_(*(u32*)ui); puts_(" [+0x470] "); hex_(*(u32*)(ui+0x470)); flush_(); } }
  char nm[32]; nm[0]=0; u32 team=0;
  if(row>=0 && row<g_nobj && g_isAI[row]){ u32 P=g_rowP[row]; if(P && !IsBadReadPtr((void*)P,0xC8) && *(u32*)P==0x8C44B0u){ nameOf(P,nm,32); team=*(u32*)(P+0xAC); } }
  if(!nm[0]){ nm[0]='B'; nm[1]='r'; nm[2]='a'; nm[3]='i'; nm[4]='n'; nm[5]=0; }
  unsigned short w[200]; int n=0; for(int i=0;nm[i] && n<40;i++) w[n++]=(unsigned char)nm[i]; w[n++]=':'; w[n++]=' ';
  for(int i=0;p[i] && n<190;i++){ unsigned char c=(unsigned char)p[i]; w[n++]=(c>=32 && c<127)?c:'?'; } w[n]=0;
  ((WsCtorFn)*(u32*)0x8C30D8)((void*)g_chWs,w); g_chUI=ui; g_chSender=0; g_chTeam=team; chatCall(); ((WsDtorFn)*(u32*)0x8C3178)((void*)g_chWs);
  if(g_chatN++<200){ puts_("CHAT shown: "); puts_(nm); puts_(": "); puts_(p); flush_(); }
  g_toPkt=tp0; }
/* v103zu KIT CHOICE (USER 2026-11-08: 'have it select spawn classes based on the situation. I.e. if a spawn needs a AT Man, have an AT man spawn
   at said spawn point'). FACTS [V static BF1942.exe]: spawnPlayer 0x4ADBA0 (this = GameLogic) builds the kit key = [P+0xAC] (team) << 8 + [P+0xB0]
   (kit index) at 0x4AE13C and looks it up in the std::map at GameLogic+0x4C (find = 0x40DD80, thiscall(map, &iterator out, &key), ret 8; end
   node = [GameLogic+0x50], compared at 0x4AE16F); the node's value (node+0x10) is the kit template NAME (std::string) -> template manager
   [0x97D768] vt 0x2C -> 0x48D2C0 creates the kit; a missing key logs 'Unable to create the requested kit!' (0x8DBE68). The map is filled by
   the map's Init.con 'game.setKit <team> <index> <template>' (Iwo_Jima: 1 0 Jap_Scout .. 2 4 US_Engineer) [V rfa].
   String layout [D from the v103zg chat fact (wide string by value = 0x1C bytes, BFCPRT.dll)]: +4 inline buffer (capacity < 16) or pointer,
   +0x14 length, +0x18 capacity. 'kits' -> 'kits <n> <team>,<index>,<name> ...' (teams 1-2, indices 0-15); 'kitpref <row> <index>' (-1 = the
   game's choice) -> at the bot's next spawn [P+0xB0] = index when the key exists for its team (a preference is kept 30 s like spawnpref). */
typedef u32 *(__attribute__((thiscall)) *MapFindFn)(void*, u32*, u32*);
static int g_kitPref[MAXOBJ]; static u32 g_kitPrefT[MAXOBJ], g_kitLog;
static u32 kitNode(u32 gl, int team, int idx){ if(!gl || IsBadReadPtr((void*)gl,0x60) || team<0 || team>255 || idx<0 || idx>255) return 0;
  u32 key=((u32)team<<8)+(u32)idx, it=0; ((MapFindFn)0x40DD80)((void*)(gl+0x4C),&it,&key);
  if(!it || it==*(u32*)(gl+0x50) || IsBadReadPtr((void*)it,0x30)) return 0; return it; }
static int kitName(u32 node, char *o, int mx){ u32 s=node+0x10; u32 len=*(u32*)(s+0x14), res=*(u32*)(s+0x18); const char *c=(res<16)?(const char*)(s+4):*(const char**)(s+4);
  if(len==0 || len>=(u32)mx || !c || IsBadReadPtr((void*)c,len)) return 0;
  for(u32 i=0;i<len;i++){ unsigned char ch=(unsigned char)c[i]; if(ch<33 || ch>126) return 0; o[i]=(ch==',')?'_':(char)ch; } o[len]=0; return (int)len; }
static void cmdKits(void){ if(!g_gl) glScan(); pktBegin(); puts_("kits "); int n=0; char nm[64];
  if(g_gl) for(int t=1;t<=2;t++) for(int k=0;k<16;k++){ u32 nd=kitNode(g_gl,t,k); if(!nd) continue; n++; puts_(" "); int_(t); puts_(","); int_(k); puts_(","); if(kitName(nd,nm,64)) puts_(nm); else puts_("?"); }
  puts_(" end "); int_(n); pktEnd(); }
static void cmdKitPref(const char *p){ int bi=(int)parseF(&p); int k=(int)parseF(&p);
  if(bi>=0 && bi<g_nobj && g_isAI[bi]){ g_kitPref[bi]=k; g_kitPrefT[bi]=GetTickCount(); if(!g_kitPrefT[bi]) g_kitPrefT[bi]=1; } }
/* v104n KIT GUARD (USER 2026-11-15, first Forgotten Hope test: 'if any kits are pilot kits, have it so only bots that are planning on piloting
   aircraft spawn with that kit. If any of the kits are Crewmen, have it so only bots that are planning on crewing vehicles spawn with that
   kit'). The brain (kitsel v59z111) sends every bot a kit preference; a spawn WITHOUT a fresh one (the first wave of a round - the brain is
   still loading - or a refused / expired preference) keeps the game's own kit choice [P+0xB0]. FACT [V FH objects.rfa + level Init.con]: FH
   kit templates are named *Pilot* (3USN_Pilot, 1Jap_IJNPilot) and *TankCommander* / *Tankofficer* (5German_TankCommanderWalterP38). spawnHook:
   an AI whose kit at the spawn is such a RESTRICTED kit (same name test as kitsel.special_of_name) and was not put there by a fresh brain
   preference gets an unrestricted kit of its team instead (rotating over them); no unrestricted kit -> unchanged. 'kitguard 0' turns it off.
   Humans are never touched. */
static int ciHas(const char *s, const char *sub){ for(; *s; s++){ const char *a=s, *b=sub; while(*b){ char c=*a; if(c>='A' && c<='Z') c=(char)(c+32); if(c!=*b) break; a++; b++; } if(!*b) return 1; } return 0; }
/* v104o SPAWN KIT RECORD (USER 2026-11-16: a bot's choices are weighted by the kit he has - 'an assault class is less likely (but still can)
   to take a plane'; FH non-pilot kits carry the Chutedisabler: 'classes such as riflemen or assault can't paradrop'). The brain must know the
   kit each bot actually SPAWNED with (its own preference is not always the one applied: first wave, KITGUARD, a refused preference).
   spawnHook: after a successful spawn of an AI the kit index it was built from ([P+0xB0] read before the call) is kept per player object;
   'botkits' -> 'botkit <row>,<index> ... end <n>' for every AI row whose player has a record. */
#define SK_N 160
static u32 g_skP[SK_N], g_skT[SK_N]; static int g_skK[SK_N];
static void skSet(u32 P, int k){ int f=-1; u32 now=GetTickCount(), old=0;
  for(int i=0;i<SK_N;i++) if(g_skP[i]==P){ f=i; break; }
  if(f<0) for(int i=0;i<SK_N;i++){ if(!g_skP[i]){ f=i; break; } if(f<0 || now-g_skT[i]>old){ f=i; old=now-g_skT[i]; } }
  if(f<0) f=0; g_skP[f]=P; g_skK[f]=k; g_skT[f]=now; }
static void cmdBotKits(void){ int n=0; pktBegin(); puts_("botkit");
  for(int k=0;k<g_nobj;k++){ if(!g_isAI[k]) continue; u32 P=g_rowP[k]; if(!P) continue;
    for(int i=0;i<SK_N;i++) if(g_skP[i]==P){ puts_(" "); int_(k); puts_(","); int_(g_skK[i]); n++; break; } }
  puts_(" end "); int_(n); pktEnd(); }
static int kitRestricted(const char *nm){
  if(ciHas(nm,"pilot") || ciHas(nm,"aviator") || ciHas(nm,"flieger")) return 1;
  if(ciHas(nm,"crew") || ciHas(nm,"tanker") || ciHas(nm,"tankcommander") || ciHas(nm,"tank_commander") || ciHas(nm,"tankofficer") || ciHas(nm,"tank_officer")
     || ciHas(nm,"tankdriver") || ciHas(nm,"tank_driver") || ciHas(nm,"panzerkommandant") || ciHas(nm,"panzer_kommandant") || ciHas(nm,"panzerbesatzung")
     || ciHas(nm,"panzer_besatzung") || ciHas(nm,"panzerfahrer") || ciHas(nm,"panzer_fahrer")) return 2;
  return 0; }
/* v104c SPAWN RESERVATION (USER 2026-11-10: 'make it so only bots who will get in the sub, spawn on the sub (because otherwise everyone else will
   go overboard once the sub dives)'). FACT [V Objects.rfa]: a sub's driver SpawnPoint is a spawn group of its own (Gato 79, Sub7C 78, read by the
   brain from the game files) that every AI of the team may be given. 'spawnresv <group> <row>' = only AI row <row> may spawn in that group
   (-2 = no AI; -1000 clears); an entry not refreshed for 60 s expires. spawnHook: an AI whose group [P+0xC4] is reserved for another row gets the
   usable own-team group that is not reserved and has a learned point nearest its preference target (else the first one). Humans are never moved. */
#define RESV_N 16
static int g_resvG[RESV_N], g_resvRow[RESV_N]; static u32 g_resvT[RESV_N], g_resvLog, g_resvMoved;
/* v104m (USER 2026-11-15: 'Anymore than a single bot shouldn't spawn on the submarines at the match start'; FACT [V log 22:32:39-48]: seven Axis
   bots stood on the Sub7C in the first wave - the brain's first 'spawnresv' came 5 s after it): row -3 = THE FIRST AI ROW THAT SPAWNS THERE KEEPS
   THE GROUP (the entry becomes that row), every later one is moved; the brain sends it while it loads; an unclaimed -3 entry lives 180 s */
static int resvRow(int g){ u32 now=GetTickCount(); if(g<=0) return -1000; for(int i=0;i<RESV_N;i++) if(g_resvG[i]==g && now-g_resvT[i]<(g_resvRow[i]==-3?180000u:60000u)) return g_resvRow[i]; return -1000; }
static void resvClaim(int g, int row){ for(int i=0;i<RESV_N;i++) if(g_resvG[i]==g){ g_resvRow[i]=row; g_resvT[i]=GetTickCount(); return; } }
static void cmdSpawnResv(const char *p){ int g=(int)parseF(&p); int r=(int)parseF(&p); u32 now=GetTickCount(); int f=-1;
  if(g<=0) return; for(int i=0;i<RESV_N;i++) if(g_resvG[i]==g){ f=i; break; }
  if(r==-1000){ if(f>=0) g_resvG[f]=0; return; }
  if(f<0) for(int i=0;i<RESV_N;i++) if(!g_resvG[i] || now-g_resvT[i]>=60000u){ f=i; break; }
  if(f<0) f=0; g_resvG[f]=g; g_resvRow[f]=r; g_resvT[f]=now; }
/* v105p PILOTS-ONLY CARRIER GROUPS (USER 2026-12-02 FH Iwo Jima test: 'Allied bots are spawning on the carrier despite there not being transport
   ships. As a result, a lot get stranded on the carrier. Only bots who are going to use the carrier/use the planes on the carrier should spawn on the
   carrier in this case as otherwise, they're stranded'). FACTS [V BF42AI_20261202_140220_r1.log + replay_20261202-140200 + bf42brain.log]: ~23 US
   spawns on Bunker_Hill (groups 72 / 73 - its own spawners make only planes); 15 in the first wave (replay t 25-36 s, no brain preference yet), 8
   more after a preference the game refused ('SPAWNPREF row 11 group 84 refused' -> the AI kept its own group = the carrier); 117 'SHIPHOLD ...
   nothing free to board - waits on deck'. row -4 = ONLY AN AI WHOSE FRESH BRAIN PREFERENCE (spawnpref, < 30 s) IS THIS GROUP may spawn there (the
   brain's plane jobs); any other AI is moved as for a reserved group, and when no other own usable unreserved group exists it is HELD (the hook
   returns 0, as the v105l brain hold) for at most RESV_HOLD_MS from its first held try, then spawns there. Humans are never moved or held. */
#define RESV_HOLD_MS 120000u
static u32 g_resvHoldT[MAXOBJ], g_resvHeld, g_resvHoldLog, g_prefRefLog; static u8 g_resvExpLog[MAXOBJ];   /* g_prefRefLog: a held row retries every frame - its 'SPAWNPREF ... refused' line is capped */
static void cmdSpawnPref(const char *p){ int bi=(int)parseF(&p); int id=(int)parseF(&p); float x=parseF(&p); (void)parseF(&p); float z=parseF(&p);
  if(bi>=0 && bi<g_nobj && g_isAI[bi]){ g_prefId[bi]=id; g_prefX[bi]=x; g_prefZ[bi]=z; g_prefT[bi]=GetTickCount(); if(!g_prefT[bi]) g_prefT[bi]=1; } }
static void cmdSpawnGroups(void){ u32 mgr=*(u32*)0x97D760; int ng=0;   /* every spawn group id 1..511 the game's own lookup knows + the learned points */
  if(mgr && !IsBadReadPtr((void*)mgr,0x60)) for(int id=1; id<512; id++){ u32 g=spGroup(id); if(!g) continue; ng++;
    pktBegin(); puts_("spgrp "); int_(id); puts_(" "); int_(*(int*)g); puts_(" "); int_((int)((GrpOkFn)0x484BC0)((void*)g,1));
    for(int k=0;k<g_spN;k++) if(g_spGrp[k]==g){ puts_(" "); flt_(g_spX[k]); puts_(","); flt_(g_spY[k]); puts_(","); flt_(g_spZ[k]); } pktEnd(); }
  pktBegin(); puts_("spgrp end "); int_(ng); puts_(" points "); int_(g_spN); puts_(" held "); int_((int)g_spHeldRows); puts_(" calls "); int_((int)g_spHeld); puts_(" resvheld "); int_((int)g_resvHeld); pktEnd(); }   /* v105l; v105p + resvheld (pilots-only group hold calls) */
/* v105l SPAWN HOLD (USER 2026-11-25 Mimoyecques test: 'Bots instead should hold their spawns on this map (and maps like it aka impossible to get
   to the enemy points without a vehicle) when there are no modes of transportation available, and only spawn in sufficient #'s to fill said
   transports/planes, and otherwise wait for a capture point to be taken'). FACTS [V static BF1942.exe 0x4B1320-0x4B13A9]: the respawn loop calls
   spawnPlayer (GameLogic vt[0x148]) for a player with [P+0xC4] != 0, [P+0xA9] == 0, [P+0xC0] <= 0 inside the wave window; when [P+0xA9] is still 0
   after the call it goes on to the next player and tries again on a later frame (no timer reset). [V BF42AI.log 2026-11-25 00:14-00:27]: all 300
   SPAWNHOOK calls came from that loop (return 0x4B138D), 16 AI calls returned 0 in normal play. A fresh brain preference with group id < 0
   ('spawnpref <row> -1 x 0 z') -> the hook returns 0 without calling spawnPlayer: the AI stays dead until the preference changes or lapses (30 s,
   so a stopped brain never holds anyone). Humans are never held (the AI test [P+0xA8] != 0 below). 'spgrp end' reports the rows held.
   (g_holdOn / g_spHeld / g_spHeldRows / g_holdLog are declared beside g_prefId.) */
static u8 __attribute__((thiscall)) spawnHook(void *gl, u32 P){ g_spRa=(u32)__builtin_return_address(0); g_spNs=stackRets((u32*)__builtin_frame_address(0),g_spSt,8);
  g_spCurP=P; g_spLastPt=0; g_spTgtOn=0; int jh=-1;
  if(P && !IsBadReadPtr((void*)P,0xC8) && *(u32*)P==0x8C44B0u && *(u8*)(P+0xA8)!=0){ int j=-1; for(int k=0;k<g_nobj;k++) if(g_isAI[k] && g_rowP[k]==P){ j=k; break; }
    jh=j;
    if(j>=0 && g_prefT[j] && GetTickCount()-g_prefT[j]<30000u && g_prefId[j]<0){   /* v105l: held by the brain */
      g_spHeld++;
      if(!g_holdOn[j]){ g_holdOn[j]=1; g_spHeldRows++;
        if(g_holdLog++<300){ int tp0=g_toPkt; g_toPkt=0; puts_("SPAWNHOLD row "); int_(j); puts_(" id "); int_(*(int*)(P+0x70)); puts_(" team "); int_(*(int*)(P+0xAC));
          puts_(" held by the brain (rows held so far "); int_((int)g_spHeldRows); puts_(")"); flush_(); g_toPkt=tp0; } }
      g_spCurP=0; return 0; }
    if(j>=0 && g_prefT[j] && GetTickCount()-g_prefT[j]<30000u){ int id=g_prefId[j]; int tp0=g_toPkt; g_toPkt=0;
      if(id>0){ u32 g=spGroup(id); if(g && *(int*)g==*(int*)(P+0xAC) && ((GrpOkFn)0x484BC0)((void*)g,1)){ u32 o=*(u32*)(P+0xC4); *(u32*)(P+0xC4)=(u32)id;
          puts_("SPAWNPREF row "); int_(j); puts_(" id "); int_(*(int*)(P+0x70)); puts_(" group "); int_((int)o); puts_(" -> "); int_(id); flush_(); }
        else if(g_prefRefLog++<400){ puts_("SPAWNPREF row "); int_(j); puts_(" group "); int_(id); puts_(" refused (missing / other team / not usable)"); flush_(); } }
      g_spTx=g_prefX[j]; g_spTz=g_prefZ[j]; g_spTgtOn=1; g_toPkt=tp0; }
    if(j>=0 && g_kitPrefT[j] && GetTickCount()-g_kitPrefT[j]<30000u && g_kitPref[j]>=0){ int k=g_kitPref[j], o=*(int*)(P+0xB0), tm=*(int*)(P+0xAC); int tp0=g_toPkt; g_toPkt=0;   /* v103zu */
      if(kitNode((u32)gl,tm,k)){ *(int*)(P+0xB0)=k; if(g_kitLog++<200){ puts_("KITPREF row "); int_(j); puts_(" id "); int_(*(int*)(P+0x70)); puts_(" team "); int_(tm); puts_(" kit "); int_(o); puts_(" -> "); int_(k); flush_(); } }
      else if(g_kitLog++<200){ puts_("KITPREF row "); int_(j); puts_(" kit "); int_(k); puts_(" refused (no kit of team "); int_(tm); puts_(")"); flush_(); }
      g_toPkt=tp0; }
    if(g_kitGuard){ int tm=*(int*)(P+0xAC), k0=*(int*)(P+0xB0); char nm[64]; u32 nd=kitNode((u32)gl,tm,k0);   /* v104n KIT GUARD */
      int fresh=(j>=0 && g_kitPrefT[j] && GetTickCount()-g_kitPrefT[j]<30000u && g_kitPref[j]>=0 && g_kitPref[j]==k0);
      if(!fresh && nd && kitName(nd,nm,64) && kitRestricted(nm)){ int cand[16], nc=0; char n3[64];
        for(int k=0;k<16;k++){ u32 n2=kitNode((u32)gl,tm,k); if(n2 && kitName(n2,n3,64) && !kitRestricted(n3)) cand[nc++]=k; }
        if(nc){ int k=cand[(g_kitGuardRot++)%(u32)nc]; *(int*)(P+0xB0)=k; g_kitGuardN++;
          if(g_kitGuardLog++<100){ int tp0=g_toPkt; g_toPkt=0; puts_("KITGUARD id "); int_(*(int*)(P+0x70)); puts_(" row "); int_(j); puts_(" team "); int_(tm); puts_(" kit "); int_(k0);
            puts_(" "); puts_(nm); puts_(" is a restricted kit with no fresh brain preference -> kit "); int_(k); puts_(" (total "); int_((int)g_kitGuardN); puts_(")"); flush_(); g_toPkt=tp0; } } } } }
  if(P && !IsBadReadPtr((void*)P,0xC8) && *(u32*)P==0x8C44B0u && *(u8*)(P+0xA8)!=0){   /* v104c spawn reservation (sub spawn groups) */
    int g0=*(int*)(P+0xC4), rr=resvRow(g0);
    if(rr!=-1000){ int j2=-1; for(int k=0;k<g_nobj;k++) if(g_isAI[k] && g_rowP[k]==P){ j2=k; break; }
      if(rr==-3 && j2>=0){ resvClaim(g0,j2); rr=j2; { int tp1=g_toPkt; g_toPkt=0; puts_("SPAWNRESV group "); int_(g0); puts_(": first AI row "); int_(j2); puts_(" keeps it, later ones are moved"); flush_(); g_toPkt=tp1; } }
      int pickOk=(rr==-4 && j2>=0 && g_prefT[j2] && GetTickCount()-g_prefT[j2]<30000u && g_prefId[j2]==g0);   /* v105p: the brain's own pick of this group */
      if(pickOk){ g_resvHoldT[j2]=0; g_resvExpLog[j2]=0; }
      if(rr!=j2 && rr!=-3 && !pickOk){ int tm=*(int*)(P+0xAC), best=0; float bd=1e30f;
        for(int id=1; id<512; id++){ if(id==g0 || resvRow(id)!=-1000) continue; u32 gg=spGroup(id);
          if(!gg || *(int*)gg!=tm || !((GrpOkFn)0x484BC0)((void*)gg,1)) continue;
          float d=1e29f; if(g_spTgtOn) for(int q=0;q<g_spN;q++) if(g_spGrp[q]==gg){ float dx=g_spX[q]-g_spTx, dz=g_spZ[q]-g_spTz; if(dx*dx+dz*dz<d) d=dx*dx+dz*dz; }
          if(d<bd){ bd=d; best=id; } }
        int tp0=g_toPkt; g_toPkt=0;
        if(best){ *(u32*)(P+0xC4)=(u32)best; g_resvMoved++; if(j2>=0){ g_resvHoldT[j2]=0; g_resvExpLog[j2]=0; } if(g_resvLog++<300){ puts_("SPAWNRESV row "); int_(j2); puts_(" group "); int_(g0); puts_(" is reserved for "); int_(rr); puts_(" -> group "); int_(best); flush_(); } }
        else if(rr==-4 && j2>=0){ u32 now=GetTickCount();   /* v105p: nowhere else - wait for another group, at most RESV_HOLD_MS */
          int first=!g_resvHoldT[j2] || now-g_resvHoldT[j2]>=RESV_HOLD_MS+60000u;   /* a clock left from an earlier life / round (no spawn since) starts again */
          if(first){ g_resvHoldT[j2]=now?now:1; g_resvExpLog[j2]=0; }
          if(now-g_resvHoldT[j2]<RESV_HOLD_MS){ g_resvHeld++;
            if(first && g_resvHoldLog++<300){ puts_("SPAWNRESV row "); int_(j2); puts_(" group "); int_(g0); puts_(" is for the brain's own picks (pilots) - no other usable group: held (total "); int_((int)g_resvHeld); puts_(")"); flush_(); }
            g_toPkt=tp0; g_spCurP=0; g_spTgtOn=0; return 0; }
          /* review: the clock stays set (a failed spawnPlayer must not start a new 120 s hold); cleared after a spawn / pick / move */
          if(!g_resvExpLog[j2]){ g_resvExpLog[j2]=1; if(g_resvLog++<300){ puts_("SPAWNRESV row "); int_(j2); puts_(" group "); int_(g0); puts_(" pilots only, held "); int_((int)(RESV_HOLD_MS/1000u)); puts_(" s - no other usable group, spawns there"); flush_(); } } }
        else if(g_resvLog++<300){ puts_("SPAWNRESV row "); int_(j2); puts_(" group "); int_(g0); puts_(" reserved for "); int_(rr); puts_(" - no other usable group, spawns there"); flush_(); }
        g_toPkt=tp0; } } }
  int skAI=0, skKit=-1; if(P && !IsBadReadPtr((void*)P,0xC8) && *(u32*)P==0x8C44B0u && *(u8*)(P+0xA8)!=0){ skAI=1; skKit=*(int*)(P+0xB0); }   /* v104o */
  u8 r=((SpawnFn)0x4ADBA0)(gl,P); onSpawned(P,r);
  if(r && jh>=0){ g_resvHoldT[jh]=0; g_resvExpLog[jh]=0; }   /* v105p: a spawned row's next life starts a new pilots-only hold clock */
  if(r && jh>=0 && g_holdOn[jh]){ g_holdOn[jh]=0;   /* v105l: a held row spawned (the brain released it) */
    if(g_holdLog++<300){ int tp0=g_toPkt; g_toPkt=0; puts_("SPAWNHOLD row "); int_(jh); puts_(" released - spawned"); flush_(); g_toPkt=tp0; } }
  if(r && skAI && skKit>=0 && skKit<256) skSet(P,skKit);   /* v104o: the kit this AI spawned with */
  if(r && g_spLastPt && P && !IsBadReadPtr((void*)P,0xC8)){ u32 body=*(u32*)(P+0x98); float *m=0;   /* learn the point's position */
    if(body && !IsBadReadPtr((void*)body,0x420) && *(u32*)body==0x8EB128u){ u32 bv=*(u32*)body; if(inText(*(u32*)(bv+0x3C))) m=((float *(__attribute__((thiscall)) *)(void*))*(u32*)(bv+0x3C))((void*)body); }
    if(m && !IsBadReadPtr(m,64)){ int k=spKnown(g_spLastPt); if(k<0 && g_spN<SP_MAX) k=g_spN++;
      if(k>=0){ g_spPt[k]=g_spLastPt; g_spGrp[k]=g_spLastGrp; g_spId[k]=*(int*)(P+0xC4); g_spX[k]=m[12]; g_spY[k]=m[13]-1.0f; g_spZ[k]=m[14]; } } }
  g_spCurP=0; g_spTgtOn=0; return r; }
/* v103zb GL70 (USER 2026-11-05: ship drivers leave the seat at once). FACT [V s8t17 SEATWATCH id 251]: at the Fletcher wheel the body sat at
   the ship origin (1845, 20.84, 2500); 266 ms later SEATCHG seat -> body (same body 0x184AA2E8, no respawn) and the body at (2113.0, 32.18,
   2713.8) = a carrier spawn point; single writes via 0x54A011 > 0x4AA656 > 0x4B0CE6 and 0x40F748 > 0x4B0D5E (both inside 0x4B0C40, the second
   spawn path); 0x4AA656 lies in 0x4AA490 = GameLogic vt slot 0x70 (0x8D8E18) [V static], thiscall 2 args (ret 8). This wrapper logs each
   call for an AI player: its id, seated before / after, arg 2, the call site and return-address-like words on the stack (first 6). */
typedef u32 (__attribute__((thiscall)) *Gl70Fn)(void*, u32, u32); static u32 g_gl70N;
/* v103zc PENDSPAWN (s8t18 FACT [V]: all 29 GL70 seat exits had ONE stack 0x4B0CE6 0x740BC9 0x792EE4 0x45BB57 0x793101 0x78D59E, every one
   'seated 1 -> 0' for an AI player). [V static]: 0x4B0C40 = vtable 0x8D8A68 slot 0xE4 (0x8D8B4C), thiscall(this, P) ret 4 -> u8; it acts only
   when [P+0xA9] != 0 and [P+0xC4] (spawn point) != 0: exits the seat (GameLogic vt 0x70 when P's controlled object != [P+0x98]), sets
   [P+0xA9] = 0 and moves the player to that spawn point (s8t17: bot3 at the Fletcher wheel -> carrier spawn point, same body). Its caller is
   the native AI routine 0x78D570 (class vt 0x938EE0 slot 0xD0: 'call [edi+0xE4]' -> return 0x78D59E). While the brain is alive, a SEATED
   AI player's pending spawn is refused (returns 0 like the function's own 'nothing pending' early-out); on-foot / dead players unchanged. */
typedef u8 (__attribute__((thiscall)) *PendFn)(void*, u32); static u32 g_pendBlk, g_pendPass, g_pendLog;
static u8 __attribute__((thiscall)) pendHook(void *self, u32 P){
  if(brainHolds() && P && !IsBadReadPtr((void*)P,0xC8) && *(u32*)P==0x8C44B0u && *(u8*)(P+0xA8)!=0 && *(u8*)(P+0xA9) && *(u32*)(P+0xC4) && *(u32*)(P+0x64)!=*(u32*)(P+0x98)){   /* v105v: brainHolds */
    g_pendBlk++; if(g_pendLog++<30){ int tp0=g_toPkt; g_toPkt=0; puts_("PENDSPAWN refused id "); int_(*(int*)(P+0x70)); puts_(" seated, spawn point "); hex_(*(u32*)(P+0xC4)); puts_(" from "); hex_((u32)__builtin_return_address(0)); puts_(" (count "); int_((int)g_pendBlk); puts_(")"); flush_(); g_toPkt=tp0; }
    return 0; }
  if(P && !IsBadReadPtr((void*)P,0xC8) && *(u8*)(P+0xA9) && *(u32*)(P+0xC4)) g_pendPass++;
  return ((PendFn)0x4B0C40)(self,P); }
static u32 __attribute__((thiscall)) gl70Hook(void *gl, u32 a1, u32 a2){ u32 ra=(u32)__builtin_return_address(0);
  int ai=0, id=-1, s0=-1; if(a1 && !IsBadReadPtr((void*)a1,0xC8) && *(u32*)a1==0x8C44B0u){ ai=*(u8*)(a1+0xA8)!=0; id=*(int*)(a1+0x70); s0=*(u32*)(a1+0x64)!=*(u32*)(a1+0x98); }
  u32 st[6]; int ns=0; { u32 *sp=(u32*)__builtin_frame_address(0); for(int i=0;i<96 && ns<6;i++){ if(IsBadReadPtr(sp+i,4)) break; u32 v=sp[i];
      if(v>0x401005 && v<0x8C3000 && !IsBadReadPtr((void*)(v-6),6) && (*(u8*)(v-5)==0xE8 || *(u8*)(v-6)==0xFF || *(u8*)(v-3)==0xFF || *(u8*)(v-2)==0xFF)) st[ns++]=v; } }
  u32 r=((Gl70Fn)0x4AA490)(gl,a1,a2);
  if(ai && g_gl70N++<60){ int tp0=g_toPkt; g_toPkt=0; int s1=*(u32*)(a1+0x64)!=*(u32*)(a1+0x98);
    puts_("GL70 id "); int_(id); puts_(" seated "); int_(s0); puts_(" -> "); int_(s1); puts_(" a2 "); hex_(a2); puts_(" ret "); hex_(r); puts_(" from "); hex_(ra); puts_(" stack");
    for(int i=0;i<ns;i++){ puts_(" "); hex_(st[i]); } flush_(); g_toPkt=tp0; }
  return r; }
static void spawnTraceTick(void){ if(!g_spwBody) return; u32 t=GetTickCount(); int tp0=g_toPkt; g_toPkt=0;
  if(g_spwP && !IsBadReadPtr((void*)g_spwP,0xC8) && *(u32*)g_spwP==0x8C44B0u){ u32 se=*(u32*)(g_spwP+0x64), bo=*(u32*)(g_spwP+0x98);
    if(se!=g_spwSeat || bo!=g_spwB98){ puts_("SEATCHG id "); int_(g_spwId); puts_(" t+"); int_((int)(t-g_spwT0)); puts_(" seat "); hex_(g_spwSeat); puts_(" -> "); hex_(se);
      puts_(" (vt "); hex_(se && !IsBadReadPtr((void*)se,4) ? *(u32*)se : 0); puts_(") body "); hex_(g_spwB98); puts_(" -> "); hex_(bo); flush_(); g_spwSeat=se; g_spwB98=bo; } }
  if(!IsBadReadPtr(g_spwM,64)){ float x=g_spwM[12], y=g_spwM[13], z=g_spwM[14]; float dx=x-g_spwX, dy=y-g_spwY, dz=z-g_spwZ;
    if(dx*dx+dy*dy+dz*dz>0.25f && g_spwLast<40){ g_spwLast++; puts_("SPAWNTRACE id "); int_(g_spwId); puts_(" t+"); int_((int)(t-g_spwT0)); puts_(" pos "); flt_(x); puts_(" "); flt_(y); puts_(" "); flt_(z); flush_(); g_spwX=x; g_spwY=y; g_spwZ=z; } }
  if(t-g_spwT0>2500){ puts_("SPAWNWATCH id "); int_(g_spwId); puts_(" writers");
    for(int k=0;k<8 && g_wAddr[k];k++){ puts_(" "); hex_(g_wAddr[k]); puts_(":"); int_((int)g_wCnt[k]); }
    puts_(" | chains"); for(int j=0;j<8;j++) if(g_cnN[j]){ puts_(" "); hex_(g_cn[j][0]); puts_(">"); hex_(g_cn[j][1]); puts_(">"); hex_(g_cn[j][2]); puts_(":"); int_((int)g_cnN[j]); }
    flush_(); g_watchAddr=0; g_armReq=1; g_spwBody=0; g_spwP=0; for(int j=0;j<8;j++) g_cnN[j]=0; }
  g_toPkt=tp0; }
static int objSeated(u32 so){ u32 b=bodyOf(so); if(!b || IsBadReadPtr((void*)(b+0x418),4)) return 0; u32 P=*(u32*)(b+0x418);   /* v103q: [P+0x64] != [P+0x98] as B field 25 */
  return P && !IsBadReadPtr((void*)P,0xA0) && *(u32*)P==0x8C44B0u && *(u32*)(P+0x64)!=*(u32*)(P+0x98); }
/* v105n SEATED RESPAWN RELINK (USER 2026-11-28 18:40 Omaha: 'The missing link itself: why the DLL misses respawns into a beached craft is still
   unknown ... Please fix this' / 'bots still fail to eject on many occasions and die in the process'). FACTS [V BF42AI_20261128_184030_r1.log, scratchpad
   dll_relink.py + rep_seat2.py on replay_20261128-184020]: all 19 beach-entered landing-craft stays over 6 s (up to 50.6 s) were players UNREG in the
   census while seated (row 19 / id 235 seated-unreg in censuses 10-14); their rows died ('RESPAWN row N') and were RELINKed only after a census EJECT
   put them on foot ('UNREG .. foot', then 'RELINK bot N'). [V code]: a row's soldier follows its perception owner in relinkAll, which takes only an
   object passing soldierMat (vt 0x936BA0) - an AI spawned INTO a seat has a soldier of vt 0x936D60 (v105c SEATED_SOLDIER_VT, [+0x3C] = its seat PCO),
   and the owner = PCO branch took only a 0x936BA0 soldier from the seat's body: refused every tick, the row kept its dead soldier. onPlan's v105b
   SEATREG links such soldiers only for NEW input objects - a known row that respawns seated was never linked. NOW: the PCO branch takes a 0x936D60
   soldier too, and an owner of vt 0x936D60 whose seat / body / player seatedSoldier finds is linked like SEATREG (g_aiSoldier, kind 2, g_bseat +
   body, g_rowP, g_seatReg) - unless the row's current soldier is that same live body (a brain-seated bot keeps its link) or another row has it.
   RELINKSEAT lines; RELINKQ = a refused owner of a row whose body is dead / gone (what it is). */
static int seatedSoldier(u32 r, u32 *pb, u32 *pP, u32 *ps);
static u32 g_seatRelN, g_relQLog;
// v105t (s8t368, USER 2026-12-08): SEATKEEP - a bot that changes seats keeps its own soldier. FACTS [V BF42AI.log 2026-12-08 01:36 Wake, lines 7046-7471]:
//   bot 62 (id 234, body 0x1C2DF824, soldier 0x26C5D1C0 - ROSTER 36-47 'ok 1 seat 1' while it drove the M3A1) pressed key 2 and the game moved it
//   to M3A1Browning_PCO1. Its perception owner then resolved to that seat's own soldier 0x2A2A13B0 (vt 0x936D60 - bot 36 had respawned into the
//   same seat with it, line 5440), and right after each census for a tick to 0x26C5D1C0 / 0x2A292078 (vt 0x936BA0): RELINKSEAT and RELINK 5 + 5
//   times. RELINKSEAT took the seat soldier with 'body by census' (seatedSoldier 2: the body is no child of the gun PCO) and cleared g_bseat /
//   g_bseatBody / g_seatRegBody -> ownerMat 0 (no soldier matrix for a 0x936D60 soldier, no seatReg body) = NO B ROW (brain VANISH bot62 01:36:06 /
//   :12 / :33) and botBody 0 -> seatOf 0 = not in the V row crew ('M3A1 .. crew -' 01:36:35) until the next census SEATLINK; the v103q RELINKHOLD
//   never held because objSeated() of a 0x936D60 soldier is 0 ([+0x3C] is the seat PCO, not a body) and SEATLINK makes ROSTER 'ok 0'.
//   RULE: while the row's soldier drives a LIVE body that is its AI player's current body ([P+0x98]) and that player sits in a seat, (a) a seated-spawn
//   soldier of the very seat the player controls ([P+0x64] == the seat) does not take the row (RELINKSEAT kept, g_bseat + body set as SEATLINK
//   would) and (b) no soldier driving ANOTHER body takes it (RELINK held). A respawn gives the player a new body ([P+0x98] != the old one) and an exit
//   or death ends 'seated' / 'alive', so both relink as before. Lines RELINKKEEP (max 200, one per bot per new owner). switches.txt 'seatkeep = 0'
//   (read at game start) = the v105s behaviour.
static int g_seatKeep=1; static u32 g_seatKeepN, g_seatKeepLog;
static u32 seatKeepP(u32 so){ u32 ob=bodyOf(so); if(!ob || IsBadReadPtr((void*)ob,0x420) || *(u8*)(ob+0x26D)) return 0; u32 P=*(u32*)(ob+0x418);   /* v105t: the AI player of a live, current, seated body */
  if(!P || IsBadReadPtr((void*)P,0xB0) || *(u32*)P!=0x8C44B0u || *(u8*)(P+0xA8)==0 || *(u32*)(P+0x98)!=ob || *(u32*)(P+0x64)==ob || !*(u32*)(P+0x64)) return 0; return P; }
static void seatKeepLog(int i, u32 r, u32 P, const char *why){ static u32 last[MAXOBJ]; g_seatKeepN++; if(i<0 || i>=MAXOBJ || last[i]==r || g_seatKeepLog>=200) return; last[i]=r; g_seatKeepLog++;
  char nm[40]; nm[0]=0; u32 c=*(u32*)(P+0x64); if(c && !IsBadReadPtr((void*)(c+0x4C),4)) tplName(*(u32*)(c+0x4C),nm,39);
  puts_("RELINKKEEP bot "); int_(i); puts_(" keeps soldier "); hex_(g_aiSoldier[i]); puts_(" body "); hex_(*(u32*)(g_aiSoldier[i]+0x3C)); puts_(" seat "); hex_(c); puts_(" '"); puts_(nm);
  puts_("' id "); int_(*(int*)(P+0x70)); puts_(" not "); hex_(r); puts_(" ("); puts_(why); puts_(")"); flush_(); }
// v105u (s8t369, USER 2026-12-08 Wake test 13:34): RELINKWHY - FACTS [V bf42brain.log 13:37:25 bot11 / 13:39:34 bot21 VANISH while seated in the M3A1
//   gun, BF42AI.log RELINKSEAT]: seatkeep (v105t) did not hold those rows and nothing said which of its tests failed. NOW: when a RELINKSEAT replaces a
//   row whose own AI player (g_rowP or the old body's player) is the player of that seat, one line names the first failed seatKeepP test. Max 60 lines.
static u32 g_skWhyLog;
static const char *seatKeepWhy(u32 so, u32 ss){ u32 ob=bodyOf(so); if(!ob) return "row soldier has no body"; if(IsBadReadPtr((void*)ob,0x420)) return "body unreadable";
  if(*(u8*)(ob+0x26D)) return "body dead (+0x26D)"; u32 P=*(u32*)(ob+0x418); if(!P) return "body has no player (+0x418 0)"; if(IsBadReadPtr((void*)P,0xB0)) return "player unreadable";
  if(*(u32*)P!=0x8C44B0u) return "player is no AI player (vt)"; if(*(u8*)(P+0xA8)==0) return "player not seated (+0xA8 0)"; if(*(u32*)(P+0x98)!=ob) return "player's current body is another (+0x98)";
  if(*(u32*)(P+0x64)==ob) return "player seat = its body (+0x64)"; if(!*(u32*)(P+0x64)) return "player seat 0 (+0x64)"; if(*(u32*)(P+0x64)!=ss) return "player sits in another seat (+0x64)";
  return "all tests passed"; }
static void relinkAll(void){
  /* v102v (USER 2026-11-01: seated bots the brain cannot see; s7t18 entry diag: seat occupants with no bot index): the refresh ran for kind 2 only,
     so a bot whose soldier object changed (respawn) while labelled kind 0/1 - e.g. straight back into a vehicle - kept the OLD (dead) soldier: no seat
     test, no adoption, no B row crew. Now every AI bot with a perception object is refreshed. */
  for(int i=0;i<g_nobj;i++){ u32 B=g_perc[i]; if(!g_isAI[i] || !B || IsBadReadPtr((void*)B,8) || *(u32*)B!=0x936690u || *(u32*)(B+4)!=g_obj[i]) continue;
    u32 vt=*(u32*)B; if(IsBadReadPtr((void*)(vt+0xCC),4) || !inText(*(u32*)(vt+0xCC))) continue;
    u32 h_=((Fn0)*(u32*)(vt+0xCC))((void*)B); u32 o_=resolveHandle(h_); u32 r=realOf(o_);
    /* v103n (s8t3 FACT: Midway - 59 AI rows with perception, 4 with a soldier, census 'registered 0 unreg 58'; every ship SpawnPoint seats the AI
       at spawn (setAIEnterOnSpawn 1) so no infantry plan ever registers them): when the perception owner is a SEAT (PCO, vt 0x8F8670) the row's
       soldier = the soldier of the body under that PCO whose player sits in it ([P+0x64] == PCO; adoptSeat's kind-1 walk) [U: owner = PCO -
       RELINKS / RELINKX lines verify] */
    if(r && !IsBadReadPtr((void*)r,4) && *(u32*)r==0x8F8670u){ u32 ch=*(u32*)(r+0xF0), w=0; int g=0;
      while(ch && g<64 && !IsBadReadPtr((void*)ch,0x41C)){ if(*(u32*)ch==0x8EB128u){ u32 P=*(u32*)(ch+0x418);
          if(P && !IsBadReadPtr((void*)P,0xA0) && *(u32*)P==0x8C44B0u && *(u32*)(P+0x64)==r){ u32 w2=*(u32*)(ch+0x58); if(w2 && !IsBadReadPtr((void*)w2,4) && (*(u32*)w2==g_soldierVt || *(u32*)w2==0x936D60u)) w=w2; break; } }   /* v105n: + a seated-spawn soldier */
        ch=*(u32*)(ch+0x54); g++; }
      static int nrs; if(w && w!=g_aiSoldier[i] && nrs++<120){ char nm[40]; nm[0]=0; if(!IsBadReadPtr((void*)(r+0x4C),4)) tplName(*(u32*)(r+0x4C),nm,39); puts_("RELINKS bot "); int_(i); puts_(" seat "); hex_(r); puts_(" '"); puts_(nm); puts_("' soldier "); hex_(g_aiSoldier[i]); puts_(" -> "); hex_(w); flush_(); }
      if(w) r=w; }
    if(r && r!=g_player && r!=g_aiSoldier[i] && !IsBadReadPtr((void*)r,0x40) && *(u32*)r==0x936D60u){   /* v105n SEATED RESPAWN RELINK (note above) */
      u32 sb_=0, sP_=0, ss_=0; int sr_=seatedSoldier(r,&sb_,&sP_,&ss_), skip_=0;
      if(sr_){ u32 ob_=bodyOf(g_aiSoldier[i]); if(!ob_ && g_bseat[i]) ob_=g_bseatBody[i];
        if(sr_==1 && ob_==sb_ && !IsBadReadPtr((void*)sb_,0x270) && *(u8*)(sb_+0x26D)==0) skip_=1;   /* the row already drives this live body (brain-seated) */
        if(!skip_ && g_seatKeep && ss_){ u32 kP_=seatKeepP(g_aiSoldier[i]);   /* v105t SEATKEEP (a): its own player sits in this very seat (note above) */
          if(kP_ && *(u32*)(kP_+0x64)==ss_){ skip_=3; u32 kb_=bodyOf(g_aiSoldier[i]); g_bseat[i]=1; g_bseatBody[i]=kb_; g_rowP[i]=kP_; seatKeepLog(i,r,kP_,"seat soldier of its own seat"); } }
        for(int j=0;j<g_nobj && !skip_;j++) if(j!=i && g_isAI[j] && (g_aiSoldier[j]==r || (sr_==1 && g_bseat[j] && g_bseatBody[j]==sb_))) skip_=2; }   /* another row has it */
      if(sr_ && !skip_ && g_seatKeep && ss_ && sP_ && g_skWhyLog<60){ u32 ob2_=bodyOf(g_aiSoldier[i]), oP_=0;   /* v105u RELINKWHY (note above) */
        if(ob2_ && !IsBadReadPtr((void*)ob2_,0x420)) oP_=*(u32*)(ob2_+0x418);
        if(sP_==g_rowP[i] || sP_==oP_){ g_skWhyLog++; puts_("RELINKWHY bot "); int_(i); puts_(" seat "); hex_(ss_); puts_(" (its own player sits there) seatkeep failed: "); puts_(seatKeepWhy(g_aiSoldier[i],ss_));
          puts_(" - soldier "); hex_(g_aiSoldier[i]); puts_(" -> "); hex_(r); flush_(); } }
      if(sr_ && !skip_){ u32 old=g_aiSoldier[i]; g_aiSoldier[i]=r; g_kind[i]=2; g_seatReg[i]=1; g_relinkN[i]++; g_seatRelN++;
        if(sr_==1){ g_bseat[i]=1; g_bseatBody[i]=sb_; g_seatRegBody[i]=sb_; g_rowP[i]=sP_; } else { g_bseat[i]=0; g_bseatBody[i]=0; g_seatRegBody[i]=0; }   /* sr_ 2: census SEATLINK links the body */
        if(g_seatRelN<=200){ char nm[40]; nm[0]=0; if(ss_ && !IsBadReadPtr((void*)(ss_+0x4C),4)) tplName(*(u32*)(ss_+0x4C),nm,39);
          puts_("RELINKSEAT bot "); int_(i); puts_(" soldier "); hex_(old); puts_(" -> "); hex_(r); puts_(" seat "); hex_(ss_); puts_(" '"); puts_(nm); puts_("' body "); hex_(sb_);
          if(sP_ && !IsBadReadPtr((void*)sP_,0xB0)){ puts_(" id "); int_(*(int*)(sP_+0x70)); } puts_(sr_==1?"":" (body by census)"); flush_(); } }
      else if(!sr_ && g_relQLog<60){ g_relQLog++; u32 c_=*(u32*)(r+0x3C); puts_("RELINKQ bot "); int_(i); puts_(" seated-spawn soldier "); hex_(r); puts_(" [+0x3C] "); hex_(c_);
        puts_(" vt "); hex_((c_ && !IsBadReadPtr((void*)c_,4))?*(u32*)c_:0); puts_(" - no seat / body / player found"); flush_(); }
      continue; }
    if(r && r!=g_player && r!=g_aiSoldier[i] && !soldierMat(r) && g_relQLog<60){ u32 ob_=bodyOf(g_aiSoldier[i]);   /* v105n diag: a refused owner of a row whose body is dead / gone */
      if(!g_aiSoldier[i] || !ob_ || (!IsBadReadPtr((void*)ob_,0x270) && *(u8*)(ob_+0x26D))){ g_relQLog++; u32 c_=(!IsBadReadPtr((void*)(r+0x3C),4))?*(u32*)(r+0x3C):0;
        puts_("RELINKQ bot "); int_(i); puts_(" owner "); hex_(r); puts_(" vt "); hex_(IsBadReadPtr((void*)r,4)?0:*(u32*)r); puts_(" [+0x3C] "); hex_(c_); puts_(" vt "); hex_((c_ && !IsBadReadPtr((void*)c_,4))?*(u32*)c_:0); puts_(" (row soldier dead / gone)"); flush_(); } }
    if(!r || r==g_player || r==g_aiSoldier[i] || !soldierMat(r)){
      static int nrx; if(r!=g_aiSoldier[i] && !g_aiSoldier[i] && nrx++<60){ puts_("RELINKX bot "); int_(i); puts_(" perc "); hex_(B); puts_(" h "); hex_(h_); puts_(" obj "); hex_(o_);
        puts_(" vt "); hex_((o_ && !IsBadReadPtr((void*)o_,4))?*(u32*)o_:0); puts_(" real "); hex_(r); puts_(" vt "); hex_((r && !IsBadReadPtr((void*)r,4))?*(u32*)r:0); puts_(" svt "); hex_(g_soldierVt); flush_(); }
      continue; }
    /* v103q (s8t9 FACT: 10 of 11 brain-boarded ship drivers 'left the seat after 0 s': RELINK soldier -> the seat's soldier object (pos = ship root)
       and at once back to the old soldier object, whose matrix then sat at some spawn point of the team (bot26: Enterprise driver -> Fletcher bow)
       and whose body is not seated -> B row veh 0, the brain walked the driver and pressed E): a brain-seated row (g_bseat) whose soldier link's
       player is seated never relinks to an object whose player is not seated (the B row keeps the seat). */
    if(g_bseat[i] && objSeated(g_aiSoldier[i]) && !objSeated(r)){
      static int nrh; if(nrh++<60){ puts_("RELINKHOLD bot "); int_(i); puts_(" keeps "); hex_(g_aiSoldier[i]); puts_(" (its player seated) not "); hex_(r); flush_(); }
      continue; }
    if(g_seatKeep){ u32 kP_=seatKeepP(g_aiSoldier[i]);   /* v105t SEATKEEP (b): no soldier of another body while its own live, current body sits */
      if(kP_ && bodyOf(r)!=bodyOf(g_aiSoldier[i])){ seatKeepLog(i,r,kP_,"owner drives another body"); continue; } }
    if(g_relinkLog++<300){ puts_("RELINK bot "); int_(i); puts_(" soldier "); hex_(g_aiSoldier[i]); puts_(" -> "); hex_(r); flush_(); }
    g_aiSoldier[i]=r; g_relinkN[i]++; if(bseatStale(i)==1) bseatDrop(i,"relink"); } }   /* v106s ROWGUARD */
/* v101 gun parts of a seat (game code 0x4A2190 / 0x4A2340: children = [o+0xF0] first, next sibling [c+0x54]; pt2 2026-11-01 tank MG +
   game data): DFS of the seat PCO's subtree (not into soldiers vt 0x8EB128 or other PCOs vt 0x8F8670). RotationalBundle (vt 0x8FE1B0)
   template: +0x248 inputToYaw, +0x24C inputToPitch (c_PINone = 55; MouseLookX = 4, MouseLookY = 5). yaw bundle = first bundle driven by
   input 4, pitch bundle = first bundle driven by input 5; gun = first FireArms (vt 0x8F6FD0) under the pitch bundle. Cached per bot by PCO. */
#define GPSLOTS (MAXOBJ+257)   /* v107c: + one slot per human player id (MAXOBJ + id) and the local player (MAXOBJ + 256) */
static u32 g_gpPco[GPSLOTS], g_gpY[GPSLOTS], g_gpP[GPSLOTS], g_gpG[GPSLOTS];
static int gpOk(u32 o, u32 vt){ return o && !IsBadReadPtr((void*)o,0x124) && *(u32*)o==vt; }
/* v102j (s7t3-s7t7: tank DRIVER seats never had gun fields): RotationalBundle and every class derived from it (static trace 2026-11-01: the
   object constructors that call the RotationalBundle constructor 0x57CF40 and then set their own vtable - 0x565580 0x8FB838, 0x57E6F0 0x8FE4A0,
   0x57ED00 0x8FE6B8, 0x580010 0x8FEB78, 0x580850 0x8FEC80, 0x572740 0x8FD2F4); v101 accepted only the base vtable 0x8FE1B0. The fields read
   (+0x11C yaw, +0x120 pitch, template +0x248 / +0x24C inputs, +0x200.. limits) belong to the base class. */
static int gpRot(u32 o){ return o && !IsBadReadPtr((void*)o,0x124) && isRotB(*(u32*)o); }
static u32 g_gpT[GPSLOTS];
/* v102l (static trace 2026-11-01, s7t8 TREE: root PCO -> 'lodSherman' vt 0x8FBAC8 with [o+0xF0] = 0): LodObject keeps its children (the LOD
   levels; [0] = '<name>Complex' Bundle holding the tower) in a std::vector, NOT in the [o+0xF0] list. The node pointer seen in the parent's
   child list is the object's +4 interface (vt 0x8FBAC8; ctor 0x567420 sets [obj]=0x8FBBA4, [obj+4]=0x8FBAC8, vector at obj+0x124 = allocator,
   +0x128 first, +0x12C last). From the node pointer o: first = [o+0x124], last = [o+0x128] (removeChild 0x5675E0 scans exactly this range,
   child [+0x50] == o; active LOD getter 0x5673F0 returns first[0] or first[selector]). */
static int lodKids(u32 o, u32 *f, u32 *l){ if(IsBadReadPtr((void*)o,0x12C) || *(u32*)o!=0x8FBAC8u) return 0; *f=*(u32*)(o+0x124); *l=*(u32*)(o+0x128);
  return *f && *l>=*f && *l-*f<=64 && !IsBadReadPtr((void*)*f,*l-*f); }
static void gpWalk(u32 o, int d, int inP, int *n, u32 *yb, u32 *pb, u32 *go);
static void gpNode(u32 o, int d, int inP, int *n, u32 *yb, u32 *pb, u32 *go){ if(!o || *n>=2048 || IsBadReadPtr((void*)o,0xF8)) return; u32 vt=*(u32*)o; (*n)++;
  if(vt==0x8EB128u || vt==0x8F8670u) return;
  int inP2=inP;
  if(isRotB(vt)){ u32 t=*(u32*)(o+0x4C);
    if(t && !IsBadReadPtr((void*)(t+0x248),8)){ if(!*yb && *(int*)(t+0x248)==4) *yb=o; if(!*pb && *(int*)(t+0x24C)==5){ *pb=o; inP2=1; } } }
  else if(vt==0x8F6FD0u && inP && !*go) *go=o;
  if(d>=8) return;
  u32 f,l; if(lodKids(o,&f,&l)){ for(u32 q=f;q<l;q+=4) gpNode(*(u32*)q, d+1, inP2, n, yb, pb, go); }   /* v102l */
  else gpWalk(*(u32*)(o+0xF0), d+1, inP2, n, yb, pb, go); }
static void gpWalk(u32 o, int d, int inP, int *n, u32 *yb, u32 *pb, u32 *go){   /* v102i: cap 96 -> 2048 objects; v102l: per node in gpNode */
  int g=0; while(o && *n<2048 && g<256){ if(IsBadReadPtr((void*)o,0x58)) return; gpNode(o, d, inP, n, yb, pb, go); o=*(u32*)(o+0x54); g++; } }
static void gunParts(int i, u32 pco, u32 *yb, u32 *pb, u32 *go){
  if(i<0 || i>=GPSLOTS) return;
  /* v102j: a 'no gun' result is kept 2 s only (was: forever) - the subtree under a LodObject may change [U] */
  if(g_gpPco[i]==pco && !g_gpY[i] && !g_gpP[i] && GetTickCount()-g_gpT[i]<2000) return;
  if(g_gpPco[i]==pco && gpRot(g_gpY[i]) && gpRot(g_gpP[i]) && (!g_gpG[i] || gpOk(g_gpG[i],0x8F6FD0u))){ *yb=g_gpY[i]; *pb=g_gpP[i]; *go=g_gpG[i]; return; }
  int n=0; if(IsBadReadPtr((void*)pco,0xF8) || *(u32*)pco!=0x8F8670u) return;
  gpWalk(*(u32*)(pco+0xF0), 1, 0, &n, yb, pb, go);
  g_gpPco[i]=pco; g_gpY[i]=*yb; g_gpP[i]=*pb; g_gpG[i]=*go; g_gpT[i]=GetTickCount(); }
/* v107c SEATGUN (s8t495; USER 2026-12-21: 'They can't tell where your turret points, so they act as if it points at them'). The brain knew the gun of a
   bot's seat (B fields 30-32) and nothing of a human player's. The same walk from the seat a human player P holds ([P+0x64] != his body [P+0x98]):
   the forward row of the gun's world matrix, else of its pitch bundle. Reads only. Out: S row fields 8-10 (the local player), person rows 51-53. */
static int seatGun(int slot, u32 P, float *d){ if(!P || IsBadReadPtr((void*)P,0xB0) || *(u32*)P!=0x8C44B0u) return 0; u32 s=*(u32*)(P+0x64);
  if(!s || s==*(u32*)(P+0x98) || IsBadReadPtr((void*)s,4) || *(u32*)s!=0x8F8670u) return 0;
  u32 yb=0, pb=0, go=0; gunParts(slot,s,&yb,&pb,&go); if(!pb) return 0;
  float *m=go?((GetMat)(*(u32**)go)[15])((void*)go):0; if(!m || IsBadReadPtr(m,64)) m=((GetMat)(*(u32**)pb)[15])((void*)pb); if(!m || IsBadReadPtr(m,64)) return 0;
  d[0]=m[8]; d[1]=m[9]; d[2]=m[10]; float n=d[0]*d[0]+d[1]*d[1]+d[2]*d[2]; return n>0.5f && n<2.0f; }
static void putSeatGun(int slot, u32 P){ float d[3]; if(seatGun(slot,P,d)){ for(int k=0;k<3;k++){ puts_(" "); flt_(d[k]); } } else puts_(" - - -"); }
/* v106s ROWGUARD (s8t464, USER 2026-12-18 'fix the DLL bug the game is closed' - FH Tarawa 18:18 round, two LVT4s circling. FACTS [V
   logs\BF42AI_20261218_181822_r1 ROSTER / SEATLINK / ADOPT / RELINK / DUPROW]: the game REUSES a dead bot's soldier object (pool slots 0x58 apart)
   for another player's next life while the dead row still points at it: census SEATLINK tied row 43 (id 211, dead) through the reused slot
   0x3072C070 to id 200's Lcvp driver body (DUPROW id 200 rows 43 / 55), adoptSeat tied row 44 (id 210, a JAPANESE bot, dead) through 0x3072C0C8
   to id 211's LVT4 driver body ('ADOPT bot 44 .. LVT4'); row 43's next life (RELINK -> 0x3072C228, seated in that LVT4) kept the stale g_bseat /
   g_bseatBody, census skipped SEATLINK (only while bseat 0) and the row's B row read id 200's Lcvp while its input steered id 211's LVT4 - the
   ferry's Lcvp orders drove the LVT4 astern in circles for 5 min. A row is ONE player for the whole game (its AI input / perception never
   changes; g_rowP is set from the row's own links) -> no link gives a row a body whose player is another row's or not the row's known player
   (ROWGUARD lines), and a remembered seat body that is dead / gone / another player's is dropped, one whose own player sits elsewhere is replaced
   by the census SEATLINK (SEATSTALE lines). Switch rowguard (default 1; 0 = v106r). */
static int g_rowGuard=1; static u32 g_rgN, g_rgLog, g_rgStaleN, g_rgLastP[MAXOBJ];
static int g_rowKeep=1; static u32 g_rowKeepN, g_rowKeepLog;   /* v106v ROWKEEP (rule in onPlan) */
static int plOk(u32 P){ return P && !IsBadReadPtr((void*)P,0xB0) && *(u32*)P==0x8C44B0u; }
static int rowForeign(int j, u32 P){ if(!g_rowGuard || j<0 || j>=MAXOBJ || !plOk(P)) return 0; u32 own=g_rowP[j];
  if(plOk(own) && own!=P) return 1; for(int k=0;k<g_nobj;k++) if(k!=j && g_isAI[k] && g_rowP[k]==P) return 2; return 0; }
static int rowGuardRefuse(int j, u32 P, const char *where){ int f=rowForeign(j,P); if(!f) return 0; g_rgN++;
  if(g_rgLastP[j]!=P && g_rgLog<120){ int tp0=g_toPkt; g_toPkt=0; g_rgLog++; g_rgLastP[j]=P; u32 own=g_rowP[j];
    puts_("ROWGUARD "); puts_(where); puts_(" row "); int_(j); puts_(" refused id "); int_(*(int*)(P+0x70));
    if(plOk(own)){ puts_(" (row's own id "); int_(*(int*)(own+0x70)); puts_(")"); }
    for(int k=0;k<g_nobj;k++) if(k!=j && g_isAI[k] && g_rowP[k]==P){ puts_(" (id is row "); int_(k); puts_("'s)"); break; }
    puts_(" #"); int_((int)g_rgN); flush_(); g_toPkt=tp0; }
  return 1; }
/* 1 = the remembered seat body is unreadable / not a body / dead / another player's (drop); 2 = its own player no longer controls the seat PCO the
   row's soldier sits in (the census looks for the body that does); 0 = fine or nothing remembered */
static int bseatStale(int i){ if(!g_rowGuard || i<0 || i>=MAXOBJ || !g_bseat[i] || !g_bseatBody[i]) return 0;
  u32 bb=g_bseatBody[i]; if(IsBadReadPtr((void*)bb,0x420) || *(u32*)bb!=0x8EB128u || *(u8*)(bb+0x26D)) return 1;
  u32 P=*(u32*)(bb+0x418); if(!plOk(P) || rowForeign(i,P)) return 1;
  u32 so=g_aiSoldier[i], c3=(so && !IsBadReadPtr((void*)(so+0x3C),4)) ? *(u32*)(so+0x3C) : 0;
  if(!c3 || IsBadReadPtr((void*)c3,4) || *(u32*)c3!=0x8F8670u) return 0; return *(u32*)(P+0x64)!=c3 ? 2 : 0; }
static void bseatDrop(int i, const char *where){ u32 bb=g_bseatBody[i]; g_bseat[i]=0; g_bseatBody[i]=0; g_seatRegBody[i]=0; g_rgStaleN++;
  if(g_rgLog<120){ int tp0=g_toPkt; g_toPkt=0; g_rgLog++; puts_("SEATSTALE "); puts_(where); puts_(" row "); int_(i); puts_(" soldier "); hex_(g_aiSoldier[i]);
    puts_(" drops seat body "); hex_(bb); puts_(" #"); int_((int)g_rgStaleN); flush_(); g_toPkt=tp0; } }
/* v102l ADOPT (USER 2026-11-01 'take over every crew'; s7t8: 7 tanks crewed by bots that got in natively were driven + fired by the native AI):
   a bot that sits in a vehicle seat it did NOT enter with 'use' is marked as if it had (g_bseat = 1, body remembered) -> it stays / becomes
   kind 2 = owned (native plan skipped, line 1308 keeps kind 2), B field 29 = 1, and the brain's crew / gunner code takes it like a bot it boarded.
   Kind 1 rows (native driver: [soldier+0x3C] = seat PCO, seatOf) have no body pointer -> the body is the PCO child (list [o+0xF0], next [+0x54])
   with vt 0x8EB128 whose player P = [body+0x418] (vt 0x8C44B0) controls this PCO ([P+0x64] == seat; s7t8 TREE: the soldier hangs under the
   root PCO). Kind 2 rows: body = botBody, seated when [P+0x64] != [P+0x98] (as B field 25). */
/* v103m (USER 2026-11-03 s8: AI spawning on ships goes straight into the landing craft / planes (ship SpawnPoints setAIEnterOnSpawn 1 [V Objects.rfa]),
   nobody stands on deck to man the carrier). FACT (v102l code): adopting a seated bot makes it kind 2 = native plan SKIPPED -> an adopted pilot /
   landing-craft driver is no longer driven by the native AI and the brain has no controller for those classes yet. So bots seated in a vehicle
   whose root template vehicleType (template +0x200 [V static, enum 0x4C5380]) is in g_noAdopt stay native (default: 5 Fighter, 6 DiveBomber,
   7 Bomber, 13 Submarine, 14 Lcvp, 16 LevelBomber); 'noadopt <hex mask>' changes it; 'pull <i>' adopts bot i anyway (the brain then presses E
   for it with 'use' - pulling crew out of a parked plane / attached landing craft to man its ship). */
static void adoptSeat(int i){ u32 body=0, seat=0;
  /* v102t (s7t15: spawn Sherman driver = AI player the DLL mapped to no bot (occBot -1), 2 Panzer IVs listed 'crew -' that had moved): a bot can sit in a
     DRIVER seat ([soldier+0x3C] = the PCO) while still labelled kind 0/2 - an idle native driver never runs the tank-control path that sets kind 1 ->
     the seat test now runs on [soldier+0x3C] for every kind */
  u32 so_=g_aiSoldier[i], c3c=(so_ && !IsBadReadPtr((void*)(so_+0x3C),4)) ? *(u32*)(so_+0x3C) : 0;
  if(g_kind[i]==1 || (c3c && !IsBadReadPtr((void*)c3c,4) && *(u32*)c3c==0x8F8670u)){ seat=(g_kind[i]==1)?seatOf(i):c3c; if(!seat || IsBadReadPtr((void*)seat,0xF8)) return; u32 ch=*(u32*)(seat+0xF0); int g=0;
    while(ch && g<64 && !IsBadReadPtr((void*)ch,0x41C)){ if(*(u32*)ch==0x8EB128u){ u32 P=*(u32*)(ch+0x418);
        if(P && !IsBadReadPtr((void*)P,0xA0) && *(u32*)P==0x8C44B0u && *(u32*)(P+0x64)==seat){ body=ch; break; } }
      ch=*(u32*)(ch+0x54); g++; } }
  /* v102w (s7t19 noentry diag: the last occupants the brain could not see were bots 13 / 15 / 43, kind 0, bseat 0 - native GUNNER-seat bots:
     [soldier+0x3C] = their body, its player's [P+0x64] = the seat; only kind 2 took this branch) -> kind 0 too */
  else if((g_kind[i]==2 || g_kind[i]==0) && g_aiSoldier[i]){ u32 bo=botBody(i); if(!bo || IsBadReadPtr((void*)(bo+0x418),4)) return; u32 P=*(u32*)(bo+0x418);
    if(!P || IsBadReadPtr((void*)P,0xA0) || *(u32*)P!=0x8C44B0u || *(u32*)(P+0x64)==*(u32*)(P+0x98)) return; body=bo; seat=*(u32*)(P+0x64); }
  if(!body) return;
  if(rowGuardRefuse(i, *(u32*)(body+0x418), "adopt")) return;   /* v106s ROWGUARD */
  if(!g_forceAdopt){ u32 rt=vehRoot(seat); u32 tp=(rt && !IsBadReadPtr((void*)(rt+0x4C),4)) ? *(u32*)(rt+0x4C) : 0;   /* v103m */
    if(tp && !IsBadReadPtr((void*)(tp+0x200),4)){ int vty=*(int*)(tp+0x200);
      if(chainNoAdopt(seat) && !(vty>=0 && vty<32 && ((g_noAdopt>>vty)&1))) vty=-1;   /* v103q: a craft below a ship counts as the craft */
      if((vty>=0 && vty<32 && ((g_noAdopt>>vty)&1)) || vty==-1){ if(g_noAdoptN++<60){ int tp0=g_toPkt; g_toPkt=0; char nm[40]; nm[0]=0; tplName(tp,nm,39);
          puts_("NOADOPT bot "); int_(i); puts_(" type "); int_(vty); puts_(" '"); puts_(nm); puts_("' stays native"); flush_(); g_toPkt=tp0; } return; } } }
  g_bseat[i]=1; g_bseatBody[i]=body; int k0=g_kind[i]; g_kind[i]=2; g_adoptN++;
  if(g_adoptN<=200){ int tp0=g_toPkt; g_toPkt=0; char nm[40]; nm[0]=0;   /* v102m: called while the state packet is built -> log, not packet (s7t9: no ADOPT lines) */ if(!IsBadReadPtr((void*)(seat+0x4C),4)) tplName(*(u32*)(seat+0x4C),nm,39);
    puts_("ADOPT bot "); int_(i); puts_(" kind "); int_(k0); puts_(" seat "); hex_(seat); puts_(" '"); puts_(nm); puts_("' body "); hex_(body); flush_(); g_toPkt=tp0; } }
/* v103zl DLLCOST (USER s8t43: delayed infantry responses, frame-rate drop - which side costs the time?): per 10 s window - state packets sent,
   their mean / max interval (= the game frame interval seen by the brain), state-packet build time, brain command time (count), flight
   controller time; one DLLCOST line in BF42AI.log. CAL lines (v103k human calibration) are OFF unless the brain sends 'calon 1'. */
static u32 g_dcRayUs, g_dcRayN; static u32 g_dcKey[24], g_dcKUs[24], g_dcKN[24], g_dcKMax[24];   /* v103zn: cost per command keyword (first 4 chars) */ static u32 g_dcPk, g_dcIvSum, g_dcIvMax, g_dcStSum, g_dcStMax, g_dcCmdUs, g_dcCmdMax, g_dcCmdN, g_dcFlyUs, g_dcPerUs, g_dcT0; static long long g_dcLastPk;
static u32 dcUs(long long a, long long b){ if(!g_dcPerUs){ long long fq=0; QueryPerformanceFrequency(&fq); g_dcPerUs=(u32)fq/1000000u; if(!g_dcPerUs) g_dcPerUs=1; } return (u32)(b-a)/g_dcPerUs; }
#define CMD_BUDGET_US 4000u   /* v106m: was 6000 (a 6-7 ms hitch in some frame of every 10 s [V 159 DLLCOST lines]) */   /* v103zo [D]: command time per game frame (33 ms) before the rest is left for the next frame */
static u32 g_fcUs, g_dcDefer;
/* v106m FRAMES: the game's drawn frames (the state packets follow the 33 ms game step, not the picture). The game's main loop is the only user of its
   PeekMessageA import (0x8C3648 [V static, one reference: the loop at 0x444677]); a call that finds no message ends the loop's message part, once per frame.
   Logged with DLLCOST: frames, mean rate, slowest frame, frames over 20 / 33 / 50 ms, soldiers within 100 m of the player. */
static int (WINAPI *g_peekO)(void*,void*,u32,u32,u32); static u32 g_frN, g_frMax, g_fr20, g_fr33, g_fr50;
static int WINAPI peekHook(void*m,void*w,u32 a,u32 b,u32 f){ int r=g_peekO(m,w,a,b,f);
  if(!r){ static long long fl; static u32 perUs; long long t; QueryPerformanceCounter(&t); if(!perUs){ long long q=0; QueryPerformanceFrequency(&q); perUs=(u32)q/1000000u; if(!perUs) perUs=1; }
    if(fl && t-fl<(long long)perUs*4000000){ u32 us=(u32)(t-fl)/perUs; g_frN++; if(us>g_frMax) g_frMax=us; if(us>20000u) g_fr20++; if(us>33000u) g_fr33++; if(us>50000u) g_fr50++; } fl=t; }
  return r; }
static int nearPlayer(float r);
static void dcLog(u32 t){ if(!g_dcT0){ g_dcT0=t; return; } if(t-g_dcT0<10000) return; int tp0=g_toPkt; g_toPkt=0;
  puts_("DLLCOST "); int_((int)((t-g_dcT0)/1000)); puts_(" s: state packets "); int_((int)g_dcPk); puts_(" interval avg ms "); flt_(g_dcPk?(float)g_dcIvSum/(float)g_dcPk/1000.0f:0.0f); puts_(" max ms "); flt_((float)g_dcIvMax/1000.0f);
  puts_(" | state build avg us "); int_(g_dcPk?(int)(g_dcStSum/g_dcPk):0); puts_(" max "); int_((int)g_dcStMax); puts_(" | commands "); int_((int)g_dcCmdN); puts_(" total ms "); int_((int)(g_dcCmdUs/1000)); puts_(" worst batch us "); int_((int)g_dcCmdMax);
  puts_(" (rays "); int_((int)g_dcRayN); puts_(" in "); int_((int)(g_dcRayUs/1000)); puts_(" ms)"); puts_(" | ray obj ms "); int_((int)(g_dcObjUs/1000)); puts_(" terr ms "); int_((int)(g_dcTerUs/1000)); puts_(" vertical "); int_((int)g_dcVertN); puts_(" in ms "); int_((int)(g_dcVertUs/1000)); g_dcObjUs=g_dcTerUs=g_dcVertN=g_dcVertUs=0; puts_(" | fly total ms "); int_((int)(g_dcFlyUs/1000)); puts_(" | deferred "); int_((int)g_dcDefer); g_dcDefer=0;
  puts_(" | frames "); int_((int)g_frN); puts_(" rate "); flt_((float)g_frN*1000.0f/(float)(t-g_dcT0)); puts_(" slowest ms "); flt_((float)g_frMax/1000.0f); puts_(" over 20/33/50 ms "); int_((int)g_fr20); puts_("/"); int_((int)g_fr33); puts_("/"); int_((int)g_fr50);
  puts_(" soldiers <100 m "); int_(nearPlayer(100.0f)); g_frN=g_frMax=g_fr20=g_fr33=g_fr50=0;   /* v106m FRAMES */
  puts_(" | top"); for(int r_=0;r_<6;r_++){ int bi=-1; for(int kk=0;kk<24;kk++) if(g_dcKey[kk] && g_dcKUs[kk] && (bi<0 || g_dcKUs[kk]>g_dcKUs[bi])) bi=kk; if(bi<0) break;
    char nm[5]; for(int c4=0;c4<4;c4++) nm[c4]=(char)((g_dcKey[bi]>>(8*c4))&0xFF); nm[4]=0; for(int c4=0;c4<4;c4++) if(!nm[c4]){ break; }
    puts_(" "); puts_(nm); puts_(" "); int_((int)(g_dcKUs[bi]/1000)); puts_("ms/"); int_((int)g_dcKN[bi]); puts_(" max"); int_((int)g_dcKMax[bi]); puts_("us"); g_dcKUs[bi]=0; }
  for(int kk=0;kk<24;kk++){ g_dcKey[kk]=g_dcKUs[kk]=g_dcKN[kk]=g_dcKMax[kk]=0; }
  flush_(); g_toPkt=tp0; g_dcRayUs=g_dcRayN=0;
  g_dcPk=g_dcIvSum=g_dcIvMax=g_dcStSum=g_dcStMax=g_dcCmdUs=g_dcCmdMax=g_dcCmdN=g_dcFlyUs=0; g_dcT0=t; }
/* s8t347 v105r PERSON ROWS (USER 2026-12-05 'Lets do 2': step 2 of BF42AI_review_of_DISCUSS_WITH_BURD.md - the DLL lists every player, people are
   rows of the soldier table ('way B' of DISCUSS_WITH_BURD.md section 7), so the bots see, hear and fight every person on a LAN / co-op game, not only
   the local player). Every HUMAN player of the PlayerManager list (as cmdPlayers: [0x97D76C] vt 0x8FDE10, list at +0x10, P+0xA8 == 0) except the
   local one ([PM+0x54], the player the brain tracks as 'H' with all its player-only rules) and g_humanP, with a living soldier body ([P+0x98] vt
   0x8EB128, matrix body vt[0x3C]), gets a B row after the bots' rows: index PERSON_ROW0 + player id (stable while that player stays; bot rows are < MAXOBJ),
   fields 2 and 4 = the body (no AI input / AI soldier object), owned 0, no threat / target / gun data ('-'), pose / seat / item / dying / vehicle /
   body position / team / player id as for a bot, field 50 = 1 (this row is a person). The brain never commands such a row (brainlib/ab.py
   controlled). A bot aims at one with aimt tb1 = row + 1 (aimTgt / tgtOff: personBody, never an index into the bot arrays).
   Switch 'humanrows' (0 = no person rows, as before). [U: tested with no second human - nobody else plays on this PC]. */
/* v106n LOCALHUMAN (s8t439; USER 2026-12-13, first round on a server: 'unable to see me nor shoot at me', then: friends joining a hosted match must be
   targets too). The census took the FIRST human body it met for the tracked player (g_humanP) whenever that player had no living body: in a hosted match
   every death of the host handed the host's place to a friend - the friend's row fell out below, the host (left out as the local player) had none, and the S row
   gave the friend's position with the host's team. Only the game's own local player [PM+0x54] may be taken; a dedicated server has none (0). */
static u32 localP(void){ u32 pm=*(u32*)0x97D76C; if(!pm || IsBadReadPtr((void*)pm,0x60) || *(u32*)pm!=0x8FDE10u) return 0; u32 P=*(u32*)(pm+0x54);
  return (P && !IsBadReadPtr((void*)P,0xB0) && *(u32*)P==0x8C44B0u && *(u8*)(P+0xA8)==0) ? P : 0; }
static void personRows(void){ for(int q=0;q<256;q++){ g_personBody[q]=0; g_personP[q]=0; }
  if(!g_humanRows) return; u32 pm=*(u32*)0x97D76C;
  if(!pm || IsBadReadPtr((void*)pm,0x60) || *(u32*)pm!=0x8FDE10u) return;
  u32 local=localP(), head=*(u32*)(pm+0x10); u32 n=(head && !IsBadReadPtr((void*)head,4)) ? *(u32*)head : 0; int k=0, nr=0;
  while(n && n!=head && k<256 && nr<64 && g_plen<59000 && !IsBadReadPtr((void*)n,12)){ u32 P=*(u32*)(n+8); n=*(u32*)n; k++;
    if(!P || P==local || (!local && P==g_humanP) || IsBadReadPtr((void*)P,0xC8) || *(u32*)P!=0x8C44B0u || *(u8*)(P+0xA8)!=0) continue;
    u32 bo=*(u32*)(P+0x98); if(!bo || IsBadReadPtr((void*)bo,0x420) || *(u32*)bo!=0x8EB128u) continue;   /* dead / not spawned: no row */
    u32 bv=*(u32*)bo; if(!inText(*(u32*)(bv+0x3C))) continue;
    float *m=((float *(__attribute__((thiscall)) *)(void*))*(u32*)(bv+0x3C))((void*)bo); if(!m || IsBadReadPtr(m,64)) continue;
    int pid=*(int*)(P+0x70); u32 veh=(*(u32*)(P+0x64)!=bo)?*(u32*)(P+0x64):0; float *bp=(float*)(bo+0xA4); nr++; g_personBody[pid&255]=bo; g_personP[pid&255]=P;
    puts_("B "); int_(PERSON_ROW0+(pid&255)); puts_(" "); hex_(bo); puts_(" 2 "); hex_(bo);
    puts_(" "); flt_(m[12]); puts_(" "); flt_(m[13]); puts_(" "); flt_(m[14]); puts_(" "); flt_(m[8]); puts_(" "); flt_(m[10]);
    puts_(" 0x00000000 -1 - - - -1 0");                                   /* 10-16: no threat / target / line of fire, cover state 0 */
    { float th; puts_(" "); if(terrH(m[12],m[14],&th)) flt_(th); else puts_("-"); } puts_(" 0 "); flt_(fatan2d(m[8],m[10]));   /* 17 terrain, 18 relinks, 19 heading */
    { int ps=-1, st=-1, cu=-9, dd=-1;                                       /* 20-23 as a bot's (v83) */
      if(!IsBadReadPtr((void*)(bo+0x26C),0x180)){ ps=bodyPose(bo); int ax=-1; animFlags(bo,&ax); u32 tp=*(u32*)(bo+0x4C);
        st=(tp && !IsBadReadPtr((void*)(tp+0x344),12)) ? (ax>=0 && (ax==*(int*)(tp+0x344) || ax==*(int*)(tp+0x34C))) : -1; cu=*(int*)(bo+0x3E8); dd=*(u8*)(bo+0x26D); }
      puts_(" "); int_(ps); puts_(" "); int_(st); puts_(" "); int_(cu); puts_(" "); int_(dd); puts_(" 0"); }   /* 24 owned 0 */
    puts_(" "); hex_(veh); puts_(" "); flt_(bp[0]); puts_(" "); flt_(bp[1]); puts_(" "); flt_(bp[2]); puts_(" 0");   /* 25 vehicle, 26-28 body, 29 bseat */
    puts_(" - - - - - - - - - - 0 - - "); int_(*(int*)(P+0xAC)); puts_(" - - - "); int_(pid);   /* 30-42 no gun, 43 team, 44-46, 47 player id */
    { int ci=(int)*(signed char*)(bo+0x3E8); puts_(" - "); int_(ci); } puts_(" 1"); putSeatGun(MAXOBJ+(pid&255),P); puts_("\n"); } }   /* 48 ammo, 49 item index, 50 person, 51-53 the gun of his seat (v107c) */
static int nearPlayer(float r){ float *pm=g_humanP?humanMat():(g_player?soldierMat(g_player):0); if(!pm) return -1; int n=0;   /* v106m FRAMES */
  for(int i=0;i<g_nobj;i++){ if(!g_isAI[i]) continue; float *m=ownerMat(i); if(!m) continue; float dx=m[12]-pm[12], dz=m[14]-pm[14]; if(dx*dx+dz*dz<r*r) n++; } return n; }
static void netTick(void){ if(g_netState==0) netInit(); if(g_netState!=1) return;
  { static long long lr; static u32 perMs; long long tr; if(!perMs){ long long fq=0; QueryPerformanceFrequency(&fq); perMs=(u32)fq/1000u; if(!perMs) perMs=1; }
    QueryPerformanceCounter(&tr); if((u32)(tr-lr) < perMs) return; lr=tr; } /* v56: 1 ms gate (was GetTickCount ~16 ms); u32 math: no __alldiv */
  { static char b[4096]; static int bn, bp; SIN from; static u32 perUs; long long q0=0,q1=0,qa=0,qb=0; u32 fr=0, frN=0, nc=0;   /* v103w RAYCOST (s8t14 stutter = nav3d ray bursts [V CAL ticks]; DLL cost per ray unmeasured) */
    if(!perUs){ long long fq=0; QueryPerformanceFrequency(&fq); perUs=(u32)fq/1000000u; if(!perUs) perUs=1; } QueryPerformanceCounter(&q0);
    for(int i=0;i<256;i++){ /* v56: 256 commands per tick (was 32; v55 brain loop waited up to 400 ms for ray replies) */
      if(g_fcUs + (u32)(qb>q0?(qb-q0):0)/perUs > CMD_BUDGET_US){ g_dcDefer++; break; }   /* v103zo (s8t49 DLLCOST [V]: worst batch 20-22 ms per 10 s, state interval max 53-56 ms = a visible hitch): per-frame command budget; the rest waits for the next frame */
      if(bp>=bn){ int fl=16; int n=recvfrom(g_sock,b,4095,0,&from,&fl); if(n<=0) break; b[n]=0; bn=n; bp=0; }   /* v106m CMDBATCH: one command per line; a batch the budget cuts goes on next time */
      char *c=b+bp; { int e=bp; while(e<bn && b[e]!='\n') e++; b[e]=0; bp=e+1; } if(!*c) continue; g_inBatch=1;
      int r=(c[0]=='r' && c[1]=='a' && c[2]=='y'); QueryPerformanceCounter(&qa); netCommand(c); nc++; QueryPerformanceCounter(&qb); { u32 us_=(u32)(qb-qa)/perUs; if(r){ fr+=us_; frN++; }
        u32 key=0; for(int c4=0;c4<4 && c[c4] && c[c4]!=' ';c4++) key|=((u32)(u8)c[c4])<<(8*c4);   /* v103zn */
        int kk; for(kk=0;kk<24 && g_dcKey[kk] && g_dcKey[kk]!=key;kk++){} if(kk<24){ g_dcKey[kk]=key; g_dcKUs[kk]+=us_; g_dcKN[kk]++; if(us_>g_dcKMax[kk]) g_dcKMax[kk]=us_; } } }
    g_inBatch=0; rbFlush(); QueryPerformanceCounter(&q1); { u32 cd=(u32)(q1-q0)/perUs; g_rcN+=frN; g_rcUs+=fr; if(fr>g_rcMaxUs){ g_rcMaxUs=fr; g_rcMaxN=frN; } if(cd>g_cdMaxUs){ g_cdMaxUs=cd; g_cdMaxN=nc; } g_fcUs+=cd; if(nc){ g_dcCmdUs+=cd; g_dcCmdN+=nc; if(cd>g_dcCmdMax) g_dcCmdMax=cd; g_dcRayUs+=fr; g_dcRayN+=frN; } } }
  static u32 last, tick; u32 t=GetTickCount(); if(t-last<10) return; last=t; tick++;   /* v96 (USER: max tick rate): state every game frame (~31 ms; GetTickCount steps ~15.6 ms) - was every 50 ms */
  long long qs0; QueryPerformanceCounter(&qs0); if(g_dcLastPk){ u32 iv=dcUs(g_dcLastPk,qs0); g_dcIvSum+=iv; if(iv>g_dcIvMax) g_dcIvMax=iv; } g_dcLastPk=qs0;   /* v103zl */ g_fcUs=0;   /* v103zo: a new frame's command budget */
  relinkAll(); /* v60 */ spawnTraceTick(); /* v103v */
  pktBegin(); puts_("S "); int_((int)tick); puts_(" "); hex_(g_playerHandle);
  { float *pm=g_humanP?humanMat():(g_player?soldierMat(g_player):0); if(pm){ puts_(" "); flt_(pm[12]); puts_(" "); flt_(pm[13]); puts_(" "); flt_(pm[14]);
      puts_(" "); flt_(pm[8]); puts_(" "); flt_(pm[10]); } else puts_(" - - - - -"); } putSeatGun(MAXOBJ+256,g_humanP); puts_("\n");   /* v103f (USER 2026-11-02: bots must notice the human's distant fire): + forward row x z of the human's matrix */
  for(int i=0;i<g_nobj && g_plen<59000;i++){ if(!g_isAI[i]) continue; if(g_rel[i]) isInf(i); /* v103s */ if(g_adopt && !g_bseat[i] && !isNative(i)) adoptSeat(i); float *m=ownerMat(i); if(!m) continue;
    { static u32 s_sol[MAXOBJ], s_t0[MAXOBJ], s_tl[MAXOBJ]; static int s_n[MAXOBJ]; static u32 s_lines;   /* v103p SPAWNY: a new soldier's height for 4 s (s8t5: fall through the deck or placed at the water?) */
      if(g_aiSoldier[i]!=s_sol[i]){ s_sol[i]=g_aiSoldier[i]; s_t0[i]=t; s_tl[i]=t-1000; s_n[i]=0; }
      if(s_lines<2500 && s_n[i]<10 && t-s_t0[i]<4000 && t-s_tl[i]>=400){ int tp0=g_toPkt; g_toPkt=0; s_tl[i]=t; s_n[i]++; s_lines++;
        puts_("SPAWNY bot "); int_(i); puts_(" t+"); int_((int)(t-s_t0[i])); puts_(" sol "); hex_(g_aiSoldier[i]); puts_(" kind "); int_(g_kind[i]); puts_(" bseat "); int_(g_bseat[i]);
        puts_(" pos "); flt_(m[12]); puts_(" "); flt_(m[13]); puts_(" "); flt_(m[14]); flush_(); g_toPkt=tp0; } }
    puts_("B "); int_(i); puts_(" "); hex_(g_obj[i]); puts_(" "); int_(g_kind[i]); puts_(" "); hex_(g_aiSoldier[i]);
    puts_(" "); flt_(m[12]); puts_(" "); flt_(m[13]); puts_(" "); flt_(m[14]); puts_(" "); flt_(m[8]); puts_(" "); flt_(m[10]);
    u32 h=(g_thrH[i] && t-g_thrT[i]<15000)?g_thrH[i]:0; puts_(" "); hex_(h); puts_(" "); int_(h?(int)(t-g_thrT[i]):-1);
    float *tm=h?targetMat(resolveHandle(h)):0; if(tm){ puts_(" "); flt_(tm[12]); puts_(" "); flt_(tm[13]); puts_(" "); flt_(tm[14]); } else puts_(" - - -");
    puts_(" "); int_(h&&g_perc[i]?lofClearH(i,h):-1); puts_(" "); int_(g_cv[i].st);
    { float th; puts_(" "); if(terrH(m[12],m[14],&th)) flt_(th); else puts_("-"); } puts_(" "); int_((int)g_relinkN[i]);
    { float *gf=gunFwd(i); puts_(" ");   /* v89 (g2: brain fireAsk 18x lower - it judged aim by the gun while the gate steered the camera):
         aimw 3 -> field 19 = the launch-matrix (camera) yaw while fresh (< 250 ms, from the aim controller), else gunFwd */
      if(g_aimWMode==3 && g_srcYawT[i] && GetTickCount()-g_srcYawT[i]<250) flt_(g_srcYaw[i]); else if(gf) flt_(fatan2d(gf[0],gf[2])); else puts_("-"); }
    { u32 bo=(g_kind[i]==2 && g_aiSoldier[i])?botBody(i):0; int ps=-1, st=-1, cu=-9, dd=-1;   /* v83: game state fields 20-24 */
      if(bo && !IsBadReadPtr((void*)(bo+0x26C),0x180)){ ps=bodyPose(bo); int ax=-1; animFlags(bo,&ax); u32 tp=*(u32*)(bo+0x4C);
        st = (tp && !IsBadReadPtr((void*)(tp+0x344),12)) ? (ax>=0 && (ax==*(int*)(tp+0x344) || ax==*(int*)(tp+0x34C))) : -1; cu=*(int*)(bo+0x3E8); dd=*(u8*)(bo+0x26D); }
      puts_(" "); int_(ps); puts_(" "); int_(st); puts_(" "); int_(cu); puts_(" "); int_(dd); puts_(" "); int_(owned(i));
      { u32 P=(bo && !IsBadReadPtr((void*)(bo+0x418),4))?*(u32*)(bo+0x418):0; u32 veh=0;   /* v97: fields 25 controlled object (0 = on foot), 26-28 body position */
        if(P && !IsBadReadPtr((void*)P,0xA0) && *(u32*)P==0x8C44B0u && *(u32*)(P+0x64)!=*(u32*)(P+0x98)) veh=*(u32*)(P+0x64);
        if(!veh) g_bseat[i]=0;   /* v98: left the vehicle / died */
        { static int pmapN; if(P && pmapN<24 && !IsBadReadPtr((void*)P,0x400) && *(u32*)P==0x8C44B0u){ pmapN++; int tp0=g_toPkt; g_toPkt=0;   /* v102t probe: where the AI input object (g_obj) hangs off the player P */
            puts_("PMAP bot "); int_(i); puts_(" P "); hex_(P); puts_(" inp "); hex_(g_obj[i]); puts_(" sol "); hex_(g_aiSoldier[i]); puts_(" perc "); hex_(g_perc[i]); puts_(" refs");
            for(u32 o=0;o<0x400;o+=4){ u32 w=*(u32*)(P+o); if(w && (w==g_obj[i]||w==g_aiSoldier[i]||w==g_perc[i])){ puts_(" +"); hex_(o); puts_(w==g_obj[i]?"=inp":w==g_aiSoldier[i]?"=sol":"=perc"); } }
            u32 a4=*(u32*)(P+0xA4); if(a4 && !IsBadReadPtr((void*)a4,0x200)){ puts_(" | A4 vt "); hex_(*(u32*)a4); for(u32 o=0;o<0x200;o+=4){ u32 w=*(u32*)(a4+o); if(w && (w==g_obj[i]||w==g_aiSoldier[i]||w==g_perc[i])){ puts_(" +"); hex_(o); puts_(w==g_obj[i]?"=inp":w==g_aiSoldier[i]?"=sol":"=perc"); } } }
            flush_(); g_toPkt=tp0; } }
        puts_(" "); hex_(veh); if(bo){ float *bp=(float*)(bo+0xA4); puts_(" "); flt_(bp[0]); puts_(" "); flt_(bp[1]); puts_(" "); flt_(bp[2]); } else puts_(" - - -"); puts_(" "); int_(g_bseat[i]);   /* v98: field 29 brain-seated */
        float gpos[3]={0,0,0}; int gpok=0;   /* v102q: field 44-46 gun position */
        { u32 yb=0, pb=0, go=0;   /* v101: fields 30-39 for ANY seat with a gun (stationary MG, tank MG) - gunParts() below */
          if(veh) gunParts(i, veh, &yb, &pb, &go);
          if(pb && yb){ float *pm=((GetMat)(*(u32**)pb)[15])((void*)pb), *gm=go?((GetMat)(*(u32**)go)[15])((void*)go):0, *f=gm?gm+8:(pm?pm+8:g_zero3);   /* s8t78 audit: no matrix -> zeros, not a null read */
            int sg=(gm && pm && gm[8]*pm[8]+gm[9]*pm[9]+gm[10]*pm[10]<0.0f)?-1:1;
            { float *mp=gm?gm:pm; if(mp && !IsBadReadPtr(mp+12,12)){ gpos[0]=mp[12]; gpos[1]=mp[13]; gpos[2]=mp[14]; gpok=1; } }   /* v102q: gun object (else pitch bundle) world position */   /* field 39: gun reversed on its pitch bundle (tank MG42 setRotation 180) */
            puts_(" "); flt_(f[0]); puts_(" "); flt_(f[1]); puts_(" "); flt_(f[2]); puts_(" "); flt_(*(float*)(yb+0x11C)); puts_(" "); flt_(*(float*)(pb+0x120));
            /* fields 35-38: limits from the templates (pt2 2026-11-01: +0x200 min / +0x20C max vec3 yaw/pitch/roll; min = max = 0 -> no limit, 360 deg) */
            u32 ty=*(u32*)(yb+0x4C), tp=*(u32*)(pb+0x4C);
            if(ty && tp && !IsBadReadPtr((void*)(ty+0x200),0x18) && !IsBadReadPtr((void*)(tp+0x200),0x18)){ puts_(" "); flt_(*(float*)(ty+0x200)); puts_(" "); flt_(*(float*)(ty+0x20C)); puts_(" "); flt_(*(float*)(tp+0x204)); puts_(" "); flt_(*(float*)(tp+0x210)); }
            else puts_(" - - - -");
            puts_(" "); int_(sg); }
          else puts_(" - - - - - - - - - -");
          puts_(" "); int_(veh && !IsBadReadPtr((void*)(veh+0x50),4) && *(u32*)(veh+0x50) ? 1 : 0);   /* field 40: seat PCO hangs under another object (tank MG under the tower) */
          /* v101b field 41: vehicle health fraction. 0x484900(ecx = obj) = the game's armor-component lookup, walking up the parents
             ([o+0x50]) until an object has one (PanzerIV_Browning_PCO1 has no hasArmor -> the PanzerIV's, hitpoints 100); component vt 0x8DC7A8,
             [X+0x38] current HP, [X+0x3C] max (float, REFERENCE 2.x armor component). '-' if none. */
          { typedef u32 (__attribute__((fastcall)) *ArmFn)(u32); u32 X=veh?((ArmFn)0x484900)(veh):0;
            if(X && !IsBadReadPtr((void*)X,0x40) && *(u32*)X==0x8DC7A8u && *(float*)(X+0x3C)>0.0f){ puts_(" "); flt_(*(float*)(X+0x38) / *(float*)(X+0x3C)); } else puts_(" -"); }
          /* field 42: rounds left in the seat's gun. Game code 0x5394E0: ammo container = weapon+0x198 (or a shared weapon's when template
             +0x53C != -1); [c+4] / [c+8] = begin / end of an int vector, one int per magazine (0x53BCB3: numOfMag -1 -> [begin] = magSize);
             sum of the ints; -1 if any is negative (unlimited: MG42_unlimited magSize -1). Called through the game function. [U: live] */
          if(go){ typedef u32 (__attribute__((thiscall)) *AmFn)(void*); u32 c=((AmFn)0x5394E0)((void*)go); int tot=0, unl=0, ok=0;
            if(c && !IsBadReadPtr((void*)(c+4),8)){ int *b=*(int**)(c+4), *e=*(int**)(c+8);
              if(b && e>=b && e-b<64 && !IsBadReadPtr(b,(u32)((e-b)*4+4))){ ok=1; for(int *q=b;q<e;q++){ if(*q<0) unl=1; else tot+=*q; } } }
            puts_(" "); if(!ok) puts_("-"); else int_(unl?-1:tot); }
          else puts_(" -"); }
        /* v102m field 43: team [P+0xAC] (1 axis / 2 allies, REFERENCE 2 'Player P') - s7t9: crews adopted in their seats had no team in the brain
           (it learned teams only from infantry bodies in its inventory) -> their own vision, the enemy AT / engineer target lists all skipped them */
        puts_(" "); if(P && !IsBadReadPtr((void*)P,0xB0) && *(u32*)P==0x8C44B0u) int_(*(int*)(P+0xAC)); else puts_("-");
        /* v102q fields 44-46: gun world position (USER 2026-11-01: MG gunners aim too high - the brain guessed the muzzle as seat point + 0.4 m) */
        if(gpok){ puts_(" "); flt_(gpos[0]); puts_(" "); flt_(gpos[1]); puts_(" "); flt_(gpos[2]); } else puts_(" - - -");
        /* v102s field 47: player id [P+0x70] (REFERENCE 2 'Player P': id vt[0x44] 0x4094B0 = [P+0x70]) - rounds / hits name their shooter by it;
           s7t14: crews adopted in their seats had no id in the brain (learned only from inventory bodies) -> their shells were never attributed */
        puts_(" "); if(P && !IsBadReadPtr((void*)P,0xB0) && *(u32*)P==0x8C44B0u) int_(*(int*)(P+0x70)); else puts_("-");
        /* v102u fields 48-49 (USER 2026-11-01: infantry should resupply at ammo boxes): rounds left in the current weapon (-1 unlimited) and its item index */
        { int am=-2, ci=-1; if(bo && !veh){ u32 cw=curWeap(i); if(cw) am=ammoOf(cw); if(!IsBadReadPtr((void*)(bo+0x3E8),1)) ci=(int)*(signed char*)(bo+0x3E8); }
          puts_(" "); if(am==-2) puts_("-"); else int_(am); puts_(" "); int_(ci); } } }
    puts_("\n"); } /* v80: field 19 = gun yaw (deg) */ /* v44: + terrain height under bot; v60: + relink count (field 18) */
  personRows();   /* s8t347 v105r */
  puts_("E\n"); pktEnd();
  { long long qs1; QueryPerformanceCounter(&qs1); u32 st_=dcUs(qs0,qs1); g_dcPk++; g_dcStSum+=st_; if(st_>g_dcStMax) g_dcStMax=st_; dcLog(t); }   /* v103zl */
  if(g_calOn) calLog(t);   /* v103k; v103zl: off unless 'calon 1' */
  { static u32 lastLog; if(t-lastLog>10000){ lastLog=t; if(g_preSkip){ puts_("PRESKIP native plan actions skipped before the brain's nplan: "); int_((int)g_preSkip); puts_("\n"); } if(g_pSkipU){ puts_("NOROW plan actions skipped for AI with no row yet: "); int_((int)g_pSkipU); puts_(" | REGFAIL stages handle/resolve/realOf/soldierMat "); int_((int)g_rfStage[1]); puts_("/"); int_((int)g_rfStage[2]); puts_("/"); int_((int)g_rfStage[3]); puts_("/"); int_((int)g_rfStage[4]); puts_("\n"); } { static u32 s_set0[MAXOBJ]; int nv=0;   /* v103za VEHIN (s8t16: Daihatsus moved while their brain drivers held a zero ctl): per seated row, where input could come from */
    for(int i=0;i<g_nobj && nv<16;i++){ if(!g_isAI[i] || !(g_kind[i]==1 || g_bseat[i])) continue; int mvv=wpOn(i) || mvOn(i);   /* flags only: wpVec advances the waypoint index */ u32 ds=g_bSet[i]-s_set0[i]; s_set0[i]=g_bSet[i];
      float *in=(float*)g_obj[i]; float i3=0, i0=0; if(in && !IsBadReadPtr(in,16)){ i3=in[3]; i0=in[0]; }
      if(!mvv && !ds && i3==0.0f && i0==0.0f) continue; nv++;
      puts_("VEHIN bot "); int_(i); puts_(" kind "); int_(g_kind[i]); puts_(" ext "); int_(extOn(i)); puts_(" extThr "); flt_(g_extThr[i]); puts_(" follower "); int_(mvv); puts_(" wp "); int_(wpOn(i));
      puts_(" in3 "); flt_(i3); puts_(" in0 "); flt_(i0); puts_(" aiSetInput +"); int_((int)ds); puts_(" lastRet "); hex_(g_bSetRa[i]); puts_(" idx "); int_((int)g_bSetIdx[i]); puts_("\n"); } }
  { int nd=0;   /* v103ze RESPAWN FIELDS (s8t20 [V static]: game logic 0x4B1320.. spawns P via vt[0x148] when [P+0xC4] != 0, [P+0xA9] == 0,
     [P+0xC0] <= 0.0 and the wave check ([gl+0x614], [P+0xD4], [gl+0x2A8] + [gl+0x2AC] vs game time [0x9A2160]); s8t19/20: no AI respawned) */
    for(int j=0;j<g_nobj && nd<12;j++){ if(!g_isAI[j] || !deadRow(j)) continue; u32 P=g_rowP[j]; if(IsBadReadPtr((void*)P,0xD8)) continue; nd++;
      puts_("RESPAWN row "); int_(j); puts_(" id "); int_(*(int*)(P+0x70)); puts_(" team "); int_(*(int*)(P+0xAC)); puts_(" body "); hex_(*(u32*)(P+0x98));
      puts_(" C0 "); flt_(*(float*)(P+0xC0)); puts_(" C4 "); hex_(*(u32*)(P+0xC4)); puts_(" A9 "); int_(*(u8*)(P+0xA9)); puts_(" D4 "); hex_(*(u32*)(P+0xD4)); puts_("\n"); }
    { u32 P=g_humanP; if(P && !IsBadReadPtr((void*)P,0xD8) && *(u32*)P==0x8C44B0u){ puts_("RESPAWN human body "); hex_(*(u32*)(P+0x98)); puts_(" C0 "); flt_(*(float*)(P+0xC0));
        puts_(" C4 "); hex_(*(u32*)(P+0xC4)); puts_(" A9 "); int_(*(u8*)(P+0xA9)); puts_(" D4 "); hex_(*(u32*)(P+0xD4)); puts_("\n"); } } }
  if(g_deadRun){ puts_("DEADRUN native plan actions run for dead AI rows: "); int_((int)g_deadRun); puts_("\n"); } if(g_pendBlk || g_pendPass){ puts_("PENDSPAWN refused (seated AI) "); int_((int)g_pendBlk); puts_(" passed (on foot / dead / human) "); int_((int)g_pendPass); puts_("\n"); }
  if(g_rcN || g_cdMaxUs){ puts_("RAYCOST 10 s: rays "); int_((int)g_rcN); puts_(" avg us/ray "); int_(g_rcN?(int)(g_rcUs/g_rcN):0); puts_(" | worst frame: rays "); int_((int)g_rcMaxN); puts_(" in "); int_((int)g_rcMaxUs); puts_(" us; all commands "); int_((int)g_cdMaxN); puts_(" in "); int_((int)g_cdMaxUs); puts_(" us\n"); g_rcN=g_rcUs=g_rcMaxUs=g_rcMaxN=g_cdMaxUs=g_cdMaxN=0; } puts_("BRIDGE packets sent="); int_((int)g_netSent); puts_(" commands received="); int_((int)g_netCmds); flush_();
      /* v102v AIREG: registered AI bots, with perception / soldier, kinds, seated by [soldier+0x3C] = PCO, brain-seated (adopted / used) */
      int na=0, np=0, ns=0, k0=0, k1=0, k2=0, sp=0, bs=0;
      for(int j=0;j<g_nobj;j++){ if(!g_isAI[j]) continue; na++; if(g_perc[j]) np++; u32 so=g_aiSoldier[j]; if(so) ns++; if(g_kind[j]==0) k0++; else if(g_kind[j]==1) k1++; else k2++;
        if(so && !IsBadReadPtr((void*)(so+0x3C),4)){ u32 c=*(u32*)(so+0x3C); if(c && !IsBadReadPtr((void*)c,4) && *(u32*)c==0x8F8670u) sp++; } if(g_bseat[j]) bs++; }
      puts_("AIREG ai="); int_(na); puts_(" perc="); int_(np); puts_(" soldier="); int_(ns); puts_(" kind0/1/2="); int_(k0); puts_("/"); int_(k1); puts_("/"); int_(k2);
      puts_(" driverSeat="); int_(sp); puts_(" bseat="); int_(bs); puts_(" adopted="); int_((int)g_adoptN); flush_();
      census(); } } }   /* v103: every 2nd AIREG (20 s); v103h: every AIREG (10 s) - unregistered bots picked up sooner */
/* v103 (USER 2026-11-02 s7t27: two soldiers stood motionless in the street - the brain did not know them, Allied bots did not see them; the Priest
   gun seat held by AI player id 243 that owns no registered bot's body). CENSUS every 20 s: the scene sphere query (scene [0x97D764] vt[0x38],
   filter mask 0 = every object, centre 2048/0/2048 radius 6000) -> soldier bodies (vt 0x8EB128 at the object or 4 bytes before it), owner
   P = [body+0x418] (vt 0x8C44B0), human = [P+0xA8] == 0; registered = P owns the body of an AI row (bseat body / bodyOf(soldier)). UNREG lines
   (max 80 per run): P, id [P+0x70], team [P+0xAC], body position, seated ([P+0x64] != [P+0x98]), dead flag [body+0x26D]. */
static u32 g_ejP[64]; static int g_ejSeen[64], g_ejN[64], g_nej, g_ejDone;   /* v103b eject bookkeeping */
static int g_nrl, g_rlDone;   /* v103c (g_rowP moved up, v103ze) */
/* v103h PICKUP (USER 2026-11-03: every AI must be picked up by the brain at once). s7t47 FACT: 3 Axis soldiers (ids 194 / 217 / 220) walked
   ~92 m between censuses 1 and 2 with no row - their input objects (0x1E0BA320 / 0x1E0E3D20 / 0x1E0E2B20, allocated with the others at round start)
   first called setInput from AI code 40-60 s later (caller 0x7AF6A0 idx 16, when they met an enemy); rows are created only by such calls / the
   infantry-control hook / perception, so a soldier whose native plan made none of them stayed unknown. The census finds them (body -> player ->
   soldier via body+0x58) but had no input object to give the brain. CALIBRATION [D]: on registered on-foot rows, every path soldier -> input
   object (one pointer [so+o1], or two [[so+o1]+o2], o1 < 0x400, o2 < 0x200) is listed on the first row and kept only while it holds on every
   later row (PK_ROWS rows); the input objects' vtable is learned too. APPLY: an alive on-foot unregistered player's soldier -> the first kept
   path -> an object with that vtable = its input object -> a new row (or the row that already holds that input object is relinked to this
   soldier). Logged: PICKUP calib / PICKUP lines. */
#define PK_MAXP 48
#define PK_ROWS 6
static unsigned short g_pkO1[PK_MAXP], g_pkO2[PK_MAXP]; static int g_pkN=-1, g_pkRows, g_pkDone, g_pkLog; static u32 g_inVt;
static u32 pkFollow(u32 so,int k){ if(!so || IsBadReadPtr((void*)(so+g_pkO1[k]),4)) return 0; u32 w=*(u32*)(so+g_pkO1[k]); if(g_pkO2[k]==0xFFFF) return w;
  if(w<0x10000 || IsBadReadPtr((void*)(w+g_pkO2[k]),4)) return 0; return *(u32*)(w+g_pkO2[k]); }
static void pkCalib(void){ if(g_pkN==0 || g_pkRows>=PK_ROWS) return;
  for(int j=0;j<g_nobj && g_pkRows<PK_ROWS;j++){ if(!g_isAI[j]) continue; u32 so=g_aiSoldier[j], in=g_obj[j];
    if(!so || !in || so==g_player || !bodyOf(so) || IsBadReadPtr((void*)so,0x400) || IsBadReadPtr((void*)in,0xE8)) continue;
    if(g_pkN<0){ int n=0; g_inVt=*(u32*)in;
      for(u32 o1=0;o1<0x400 && n<PK_MAXP;o1+=4){ u32 w=*(u32*)(so+o1);
        if(w==in){ g_pkO1[n]=(unsigned short)o1; g_pkO2[n]=0xFFFF; n++; continue; }
        if(w<0x10000 || w==so || IsBadReadPtr((void*)w,0x200)) continue;
        for(u32 o2=0;o2<0x200 && n<PK_MAXP;o2+=4) if(*(u32*)(w+o2)==in){ g_pkO1[n]=(unsigned short)o1; g_pkO2[n]=(unsigned short)o2; n++; } }
      g_pkN=n; g_pkRows=1; if(!n) break; continue; }
    if(*(u32*)in!=g_inVt) continue;
    int m=0; for(int k=0;k<g_pkN;k++) if(pkFollow(so,k)==in){ g_pkO1[m]=g_pkO1[k]; g_pkO2[m]=g_pkO2[k]; m++; }
    g_pkN=m; g_pkRows++; if(!m) break; }
  if(g_pkN==0 || g_pkRows>=PK_ROWS){ puts_("PICKUP calib rows "); int_(g_pkRows); puts_(" paths "); int_(g_pkN); puts_(" inVt "); hex_(g_inVt);
    for(int k=0;k<g_pkN && k<6;k++){ puts_(" so+"); hex_(g_pkO1[k]); if(g_pkO2[k]!=0xFFFF){ puts_("/+"); hex_(g_pkO2[k]); } } flush_(); } }
/* v103i NAMES (USER 2026-11-03 s7t48 screenshot: Axis '[Frederik Gruber]' stood unresponsive ~15-25 m from the user; the logs carry no names, so
   the bot could not be matched to a row - 'going in circles'). The player name's place in P is not known [U]: the first printable run (letter
   first, 3-31 chars, NUL-terminated) at a 4-aligned offset of P (0-0x400), inline or behind a pointer, is taken; the offset is logged with it
   so the next run verifies it against the name tags the user sees. */
static int strAt(u32 a, char *out, int mx){ if(a<0x10000 || IsBadReadPtr((void*)a,32)) return 0; const unsigned char *c=(const unsigned char*)a; int n=0;
  if(!((c[0]>='A'&&c[0]<='Z')||(c[0]>='a'&&c[0]<='z')||c[0]=='[')) return 0;
  while(n<31 && c[n]>=0x20 && c[n]<0x7F) n++; if(n<3 || n>=31 || c[n]!=0) return 0;
  int sp=0, al=0; for(int k=0;k<n;k++){ if(c[k]==' ') sp++; if((c[k]|32)>='a'&&(c[k]|32)<='z') al++; } if(al<3) return 0;
  if(n>mx-1) n=mx-1; for(int k=0;k<n;k++) out[k]=(char)c[k]; out[n]=0; return 1+sp; }
static int g_nameOff=-1, g_nameInd, g_nameVotes[256];
static int nameOf(u32 P, char *out, int mx){ out[0]=0;
  if(g_nameOff>=0){ u32 a=P+(g_nameOff&0x3FF); if(g_nameInd){ if(IsBadReadPtr((void*)a,4)) return 0; a=*(u32*)a; } return strAt(a,out,mx)>0; }
  int best=-1, bi=0, bs=0; char tmp[32];
  for(u32 o=0;o<0x400;o+=4){ if(IsBadReadPtr((void*)(P+o),4)) break; int r=strAt(P+o,tmp,32), ind=0;
    if(!r){ u32 w=*(u32*)(P+o); r=strAt(w,tmp,32); ind=1; }
    if(r>bs){ bs=r; best=(int)o; bi=ind; for(int k=0;k<32;k++){ out[k]=tmp[k]; if(!tmp[k]) break; } if(r>1) break; } }
  if(best>=0 && bs>1){ int v=(best>>2)&0xFF; if(++g_nameVotes[v]>=4){ g_nameOff=best; g_nameInd=bi; puts_("NAMES offset P+"); hex_((u32)best); puts_(bi?" (pointer)":" (inline)"); flush_(); } }
  return best>=0; }
static void census(void){ static int nlog, ncen; u32 sc=*(u32*)0x97D764; if(!callable(sc,0x74) || !callable(sc,0x38)) return; g_cenN=ncen+1;   /* v105j: census number for the air list */
  u32 vec=((Fn0)*(u32*)(*(u32*)sc+0x74))((void*)sc); if(!vec || IsBadReadPtr((void*)vec,0x10)) return;
  *(u32*)(vec+8)=*(u32*)(vec+4); float q3[3]={2048.0f,0.0f,2048.0f}; u32 filt[2]={0x8EB844u,0u};
  ((QFn)*(u32*)(*(u32*)sc+0x38))((void*)sc,q3,6000.0f,vec,filt);
  u32 *b=*(u32**)(vec+4), *e=*(u32**)(vec+8); if(!b || e<b || e-b>=200000 || IsBadReadPtr(b,(u32)((e-b)*4+4))) { puts_("CENSUS query failed"); flush_(); return; }
  static u32 regP[MAXOBJ]; static int regJ[MAXOBJ]; int nr=0;
  for(int j=0;j<g_nobj;j++){ if(!g_isAI[j]) continue; int st_=bseatStale(j); if(st_==1) bseatDrop(j,"census");   /* v106s ROWGUARD */
    u32 bj=bodyOf(g_aiSoldier[j]); if(!bj) bj=g_bseatBody[j];   /* v103e: live body first (as botBody) - s7t31:
       the stale bseat body of a bot that had left / died made it 'unreg' (RELINKC newSol == oldSol via body+0x58: the row was right) */
    if(!bj){ u32 so_=g_aiSoldier[j], c3c=(so_ && !IsBadReadPtr((void*)(so_+0x3C),4)) ? *(u32*)(so_+0x3C) : 0;
      /* v103g (s7t47 FACT: census ejected REGISTERED bots from Pak40s - row 46 (id 212), row 50 (id 198), row 53 (id 210), row 59 (id 201, twice):
         a row seated natively has [soldier+0x3C] = the seat PCO (vt 0x8F8670), not a body, and no bseat body (AIREG adopted=0) -> no player ->
         'unreg' + EJECT; id 201 then stood still at its Pak40 between censuses 3 and 4): the body = the seat PCO's child soldier body whose
         player controls this seat ([P+0x64] == seat), the adoptSeat walk ([o+0xF0], next [+0x54]) */
      if(c3c && !IsBadReadPtr((void*)c3c,0xF8) && *(u32*)c3c==0x8F8670u){ u32 ch=*(u32*)(c3c+0xF0); int g=0;
        while(ch && g<64 && !IsBadReadPtr((void*)ch,0x41C)){ if(*(u32*)ch==0x8EB128u){ u32 P_=*(u32*)(ch+0x418);
            if(P_ && !IsBadReadPtr((void*)P_,0xA0) && *(u32*)P_==0x8C44B0u && *(u32*)(P_+0x64)==c3c){ bj=ch; break; } }
          ch=*(u32*)(ch+0x54); g++; } }
      }
    /* v105c SEATLINK (USER 2026-11-22 'C47 still didn't take off'. FACTS [V BF42AI.log 03:03]: the C47 pilot (id 251, SPAWNHOOK seated 1) WAS
       registered at spawn - 'NEW obj ... src=AI (plan) row 3', PERCLINK body 0 P 0 ([soldier+0x3C] = the C47 root PCO, whose matrix passes
       soldierMat) - but the PCO child walk found no body (bseat 0), so census 3 listed id 251 UNREG and census 4 EJECTed it while the noentry
       diag already matched it to row 3 by [soldier+0x3C] == [P+0x64] (occBot 3)): the player in the scene list whose controlled object [P+0x64]
       is this row's seat PCO is its player -> the row is brain-seated in that seat (g_bseat / g_bseatBody = adopted, body matrix for rows without
       a soldier matrix) and counted registered (no EJECT). [V 2026-11-22 03:12 test: SEATLINK x6 for the start C47 crew, sortie START 0 s later].
       v105d (USER 'the second [C47] did not seem to take off'): a respawned bot relinked to a seated soldier (RELINKS / relink refresh) still had
       its previous life's g_bseatBody, which made bj non-zero and skipped the link -> a body is kept only when its player controls the row's seat */
    { u32 so3=g_aiSoldier[j], c3=(so3 && !IsBadReadPtr((void*)(so3+0x3C),4)) ? *(u32*)(so3+0x3C) : 0;
      if(c3 && !IsBadReadPtr((void*)c3,0x50) && *(u32*)c3==0x8F8670u && (!g_bseat[j] || st_==2)){ u32 bk_=bj;   /* v106s: st_ 2 = own body, other seat */
        u32 P0=(bj && !IsBadReadPtr((void*)bj,0x420) && *(u32*)bj==0x8EB128u) ? *(u32*)(bj+0x418) : 0;
        if(!(P0 && !IsBadReadPtr((void*)P0,0xA0) && *(u32*)P0==0x8C44B0u && *(u32*)(P0+0x64)==c3)){ bj=0;
          for(u32 *q=b; q<e; q++){ u32 o=*q, bb=0;
            if(o && !IsBadReadPtr((void*)o,4) && *(u32*)o==0x8EB128u) bb=o; else if(o>4 && !IsBadReadPtr((void*)(o-4),4) && *(u32*)(o-4)==0x8EB128u) bb=o-4;
            if(!bb || IsBadReadPtr((void*)bb,0x420)) continue; u32 P_=*(u32*)(bb+0x418);
            if(P_ && !IsBadReadPtr((void*)P_,0xB0) && *(u32*)P_==0x8C44B0u && *(u8*)(P_+0xA8)!=0 && *(u32*)(P_+0x64)==c3){ bj=bb; break; } } }
        if(bj && rowGuardRefuse(j, *(u32*)(bj+0x418), "seatlink")) bj=0;   /* v106s ROWGUARD: never another player's body */
        if(!bj && st_==2) bj=bk_;   /* v106s: no body of its own in that seat found - keep what it had */
        else if(bj){ g_bseat[j]=1; g_bseatBody[j]=bj; g_seatReg[j]=1; g_seatRegBody[j]=bj; g_kind[j]=2;
          static int nsl; if(nsl++<200){ char nm[40]; nm[0]=0; if(!IsBadReadPtr((void*)(c3+0x4C),4)) tplName(*(u32*)(c3+0x4C),nm,39); u32 P_=*(u32*)(bj+0x418);
            puts_("SEATLINK row "); int_(j); puts_(" id "); int_(*(int*)(P_+0x70)); puts_(" team "); int_(*(int*)(P_+0xAC)); puts_(" seat "); hex_(c3); puts_(" '"); puts_(nm); puts_("' body "); hex_(bj);
            puts_(" mat "); int_(ownerMat(j)!=0); flush_(); } } } }
    u32 pj=(bj && !IsBadReadPtr((void*)(bj+0x418),4))?*(u32*)(bj+0x418):0;
    if(pj && rowGuardRefuse(j, pj, "census")) pj=0;   /* v106s ROWGUARD: a reused soldier slot does not make the row another player */
    if(pj && !IsBadReadPtr((void*)pj,4) && *(u32*)pj==0x8C44B0u){ regJ[nr]=j; regP[nr++]=pj; g_rowP[j]=pj; } }   /* v103c: remember each row's player */
  /* v103j: v103h pkCalib removed - s7t48 / s7t50 'PICKUP calib rows 1 paths 0' (no soldier -> input pointer path); onPlan registers instead */
  /* v103c: soldier objects in the scene (vt g_soldierVt / 0x936BA0 at the object or 4 bytes before) -> the body each drives ([so+0x3C]) */
  static u32 sBody[512], sSol[512]; int nsol=0; u32 svt=g_soldierVt?g_soldierVt:0x936BA0u;
  for(u32 *q=b; q<e && nsol<512; q++){ u32 o=*q, so=0;
    if(o && !IsBadReadPtr((void*)o,0x40) && *(u32*)o==svt) so=o; else if(o>4 && !IsBadReadPtr((void*)(o-4),0x44) && *(u32*)(o-4)==svt) so=o-4;
    if(so){ u32 bb=*(u32*)(so+0x3C); if(bb && !IsBadReadPtr((void*)bb,4) && *(u32*)bb==0x8EB128u){ sBody[nsol]=bb; sSol[nsol]=so; nsol++; } } }
  int nobj=(int)(e-b), nb0=0, nb4=0, nh=0, nai=0, nreg=0, nun=0, nund=0, nnp=0; ncen++;
  for(u32 *q=b; q<e; q++){ u32 o=*q, body=0;
    if(o && !IsBadReadPtr((void*)o,4) && *(u32*)o==0x8EB128u){ body=o; nb0++; }
    else if(o>4 && !IsBadReadPtr((void*)(o-4),4) && *(u32*)(o-4)==0x8EB128u){ body=o-4; nb4++; }
    if(!body || IsBadReadPtr((void*)body,0x420)) continue;
    u32 P=*(u32*)(body+0x418); if(!P || IsBadReadPtr((void*)P,0xB0) || *(u32*)P!=0x8C44B0u){ nnp++; continue; }
    if(*(u8*)(P+0xA8)==0){ nh++; if(P==localP() && !humanMat()) g_humanP=P; continue; } nai++;   /* v103k: census sets the human P for CAL when the brain has not; v106n: the local player only */   /* v103b: BYTE P+0xA8 == 0 = the human (line 227 note; v103 read a u32 - census 'human 0', id 255 counted as unreg) */
    int reg=0, rj=-1, ndup=0; for(int k=0;k<nr;k++) if(regP[k]==P){ if(!reg) rj=regJ[k]; else ndup++; reg=1; }
    { /* v103i: the soldier object now driving this body ([body+0x58], vt svt, [w+0x3C] == body - every RELINKC 'via body+0x58' line) */
      int dead_=*(u8*)(body+0x26D), seat_=*(u32*)(P+0x64)!=*(u32*)(P+0x98); u32 w=0;
      if(!IsBadReadPtr((void*)(body+0x58),4)){ w=*(u32*)(body+0x58); if(w<0x10000 || IsBadReadPtr((void*)w,0x40) || *(u32*)w!=svt || *(u32*)(w+0x3C)!=body) w=0; }
      /* v103i: a registered row whose soldier is not the one driving its player's live on-foot body = stale link (census counted the player as
         registered through the row's old soldier -> the brain steered / saw the wrong object) -> relink */
      if(reg && rj>=0 && w && !dead_ && !seat_ && g_aiSoldier[rj]!=w){ u32 old=g_aiSoldier[rj]; g_aiSoldier[rj]=w; g_relinkN[rj]++; g_rlDone++;
        static int nrb; if(nrb++<80){ puts_("RELINKB census "); int_(ncen); puts_(" row "); int_(rj); puts_(" id "); int_(*(int*)(P+0x70)); puts_(" old "); hex_(old); puts_(" -> "); hex_(w); flush_(); } }
      if(ndup){ static int ndl; if(ndl++<40){ puts_("DUPROW census "); int_(ncen); puts_(" id "); int_(*(int*)(P+0x70)); puts_(" rows"); for(int k=0;k<nr;k++) if(regP[k]==P){ puts_(" "); int_(regJ[k]); puts_(":"); hex_(g_aiSoldier[regJ[k]]); } flush_(); } }
      /* v103i ROSTER: every AI player each census - id, team, name, brain row (-1 none), row soldier == body driver, seated, dead, body position */
      { char nm[32]; nameOf(P,nm,32); float *bp=(float*)(body+0xA4);
        puts_("ROSTER "); int_(ncen); puts_(" id "); int_(*(int*)(P+0x70)); puts_(" t"); int_(*(int*)(P+0xAC)); puts_(" '"); puts_(nm); puts_("' row "); int_(rj);
        puts_(" ok "); int_(rj>=0 && w && g_aiSoldier[rj]==w); puts_(" seat "); int_(seat_); puts_(" dead "); int_(dead_); puts_(" pos "); int_((int)bp[0]); puts_(","); int_((int)bp[2]); flush_(); } }
    if(reg){ nreg++; for(int k=0;k<g_nej;k++) if(g_ejP[k]==P) g_ejP[k]=0;   /* v103g: eject tries reset once the player is registered (slot freed) */
      for(int k=0;k<g_nairp;k++) if(g_airP[k]==P) g_airP[k]=0;   /* v105j: a registered player is the brain's own row - off the air list */
      continue; }
    int dead=*(u8*)(body+0x26D); if(dead) nund++; else nun++;
    /* v105n CENSUS SEAT RELINK (note at relinkAll): an unregistered alive AI SEATED whose player a row knows (g_rowP - the v103r case: ids 252 / 222
       sat 27 s, id 235 50 s) -> that row is linked to the soldier of this body ([body+0x58], vt 0x936BA0 or the seated-spawn 0x936D60) in this seat
       (g_bseat + body, g_seatReg) - the brain then drives it (out of a beached craft at once) instead of the eject below */
    if(!dead && *(u32*)(P+0x64)!=*(u32*)(P+0x98)){ int jr=-1; for(int j=0;j<g_nobj;j++) if(g_isAI[j] && g_rowP[j]==P){ jr=j; break; }
      u32 w=(jr>=0 && !IsBadReadPtr((void*)(body+0x58),4))?*(u32*)(body+0x58):0;
      if(w && !IsBadReadPtr((void*)w,0x40) && (*(u32*)w==svt || *(u32*)w==0x936D60u)){ u32 old=g_aiSoldier[jr];
        g_aiSoldier[jr]=w; g_kind[jr]=2; g_bseat[jr]=1; g_bseatBody[jr]=body; g_seatReg[jr]=1; g_seatRegBody[jr]=body; g_relinkN[jr]++; g_rlDone++; nun--; nreg++;
        for(int k=0;k<g_nej;k++) if(g_ejP[k]==P) g_ejP[k]=0;
        static int nsc; if(nsc++<80){ char nm[40]; nm[0]=0; u32 c64=*(u32*)(P+0x64); if(c64 && !IsBadReadPtr((void*)(c64+0x4C),4)) tplName(*(u32*)(c64+0x4C),nm,39);
          puts_("SEATRELINKC census "); int_(ncen); puts_(" row "); int_(jr); puts_(" id "); int_(*(int*)(P+0x70)); puts_(" soldier "); hex_(old); puts_(" -> "); hex_(w); puts_(" seat '"); puts_(nm); puts_("' body "); hex_(body); flush_(); }
        continue; } }
    /* v103b (s7t28 census FACT: 5 Axis players seated in Pak 40s at the AT-gun spawners (ids 204 228 238 248 254, within 1.2 m of the spawners /
       parked Pak40s) stayed unregistered and motionless for the whole run; 22 unregistered before the brain connected, 14 of them registered once
       they moved): an unregistered, alive AI player SEATED in two censuses in a row while the brain is connected is made to exit with the game's
       own Use (0x4AABB0, as 'use' does for a seated bot) - on foot its AI calls setInput and the DLL registers it. Up to 3 tries per player [D]. */
    { int seated_=*(u32*)(P+0x64)!=*(u32*)(P+0x98); int s_=-1, fr=-1;
      for(int k=0;k<g_nej;k++) if(g_ejP[k]==P){ s_=k; break; } else if(fr<0 && !g_ejP[k]) fr=k;
      int keep_=0;   /* v103n: never eject from a class the brain leaves native (g_noAdopt: planes, landing craft, subs) - s8t3: on Midway that would throw
                        pilots / landing-craft crews (seated at spawn, unlinked) out of their vehicles */
      if(seated_ && chainNoAdopt(*(u32*)(P+0x64))) keep_=1;   /* v103q: any PCO up the chain (a boat hanging on a ship) */
      if(seated_ && !keep_){ for(int j=0;j<g_nobj;j++) if(g_isAI[j] && g_rowP[j]==P){ keep_=1; break; } }   /* v103r: a player a row was matched to is a
         brain / released bot (s8t10: crews released to the native AI went unregistered and were ejected within 10 s) - v103b meant players NO row knows */
      { int a_=-1, af_=-1, air_=0; u32 rt_=0;   /* v105j AIR PASSENGERS (note at g_airP): seated in a vehicle > AIRP_H up -> listed, not ejected (the brain's ejair) */
        for(int k=0;k<g_nairp;k++){ if(g_airP[k]==P){ a_=k; break; } if(af_<0 && !g_airP[k]) af_=k; }
        if(seated_ && !keep_ && !dead){ rt_=vehRoot(*(u32*)(P+0x64)); float *rm_=(rt_ && callable(rt_,0x3C))?((GetMat)(*(u32**)rt_)[15])((void*)rt_):0; float th_=0.0f;
          if(rm_ && !IsBadReadPtr(rm_,64) && terrH(rm_[12],rm_[14],&th_) && rm_[13]-th_>AIRP_H) air_=1; }
        if(air_){ if(a_<0 && (af_>=0 || g_nairp<NAIRP)){ a_=af_>=0?af_:g_nairp++; g_airP[a_]=P; g_airFirst[a_]=g_cenN; }
          if(a_>=0){ g_airRoot[a_]=rt_; g_airSeen[a_]=g_cenN; if(g_cenN-g_airFirst[a_]<AIRP_MAX_CEN){ keep_=1; g_airKept++; } } }
        else if(a_>=0 && (!seated_ || dead)) g_airP[a_]=0; }
      int lcb_=0;   /* v105m BEACHED LANDING CRAFT (note at LC_BEACH_H): seated in a landing craft lying at the beach -> out at the first sighting */
      if(seated_ && !dead && landingChain(*(u32*)(P+0x64))){ u32 rl_=vehRoot(*(u32*)(P+0x64)); if(!rl_) rl_=*(u32*)(P+0x64);   /* v105n: landingChain (names too) */
        float *ml_=(rl_ && callable(rl_,0x3C))?((GetMat)(*(u32**)rl_)[15])((void*)rl_):0; float tl_=0.0f;
        if(ml_ && !IsBadReadPtr(ml_,64) && terrH(ml_[12],ml_[14],&tl_) && ml_[13]-tl_<LC_BEACH_H){ lcb_=1; keep_=0; } }
      if(seated_ && !keep_ && humanP(P)){ keep_=1; g_humGuard++; }   /* v105k: never a human (the loop already skips them above - kept explicit) */
      if(seated_ && !keep_ && !dead && g_netCmds>0 && g_gl && !IsBadReadPtr((void*)g_gl,0x70) && *(u32*)g_gl==0x8D8DA8u){
        int new_=0; if(s_<0 && (fr>=0 || g_nej<64)){ s_=fr>=0?fr:g_nej++; g_ejP[s_]=P; g_ejSeen[s_]=ncen; g_ejN[s_]=0; new_=1; }   /* v103g: freed slots reused */
        if(s_>=0 && g_ejN[s_]<3 && (lcb_ || (!new_ && ncen-g_ejSeen[s_]>=1))){ g_ejN[s_]++; u32 c64=*(u32*)(P+0x64);   /* v105m: lcb_ at the first sighting */
          typedef u8 (__attribute__((thiscall)) *UseFn2)(void*,u32,int); ((UseFn2)0x4AABB0)((void*)g_gl,P,0);
          int after=*(u32*)(P+0x64)!=*(u32*)(P+0x98); g_ejDone+= !after;
          puts_("EJECT P "); hex_(P); puts_(" id "); int_(*(int*)(P+0x70)); puts_(" team "); int_(*(int*)(P+0xAC)); puts_(" from "); hex_(c64);
          { char nm[40]; nm[0]=0; if(c64 && !IsBadReadPtr((void*)(c64+0x4C),4) && tplName(*(u32*)(c64+0x4C),nm,39)) { puts_(" '"); puts_(nm); puts_("'"); } }
          puts_(after?" still seated":" exited"); puts_(" try "); int_(g_ejN[s_]); if(lcb_) puts_(" beached Lcvp"); flush_(); } }
      if(!seated_ && s_>=0) g_ejP[s_]=0; }   /* v103g: on foot again -> eject tries start over if it sits unregistered later */
    /* v103c: an alive ON-FOOT unregistered player that a row was matched to before = that row's soldier link went stale (respawn) -> relink the
       row to the soldier now driving this body. s7t29 FACT: 5-7 such players while all 63 rows had soldiers and 9 rows matched no live body. */
    if(!dead && *(u32*)(P+0x64)==*(u32*)(P+0x98)){ int jr=-1; for(int j=0;j<g_nobj;j++) if(g_isAI[j] && g_rowP[j]==P){ jr=j; break; }
      u32 ns=0; for(int k=0;k<nsol;k++) if(sBody[k]==body){ ns=sSol[k]; break; }
      /* v103d (s7t30 FACT: scanSoldiers 0 - soldier objects are not in the scene list): search the body (0..0x800) and the player (0..0x400) for a
         pointer w to a soldier object (vt svt) whose [w+0x3C] == this body; where it was found is logged (src 1 body / 2 player, offset) */
      int src_=0; u32 off_=0;
      if(!ns){ for(int pass=0; pass<2 && !ns; pass++){ u32 base=pass?P:body, lim=pass?0x400:0x800; if(IsBadReadPtr((void*)base,lim)) continue;
          for(u32 o2=0;o2<lim;o2+=4){ u32 w=*(u32*)(base+o2); if(w<0x10000 || IsBadReadPtr((void*)w,0x40)) continue;
            if(*(u32*)w==svt && *(u32*)(w+0x3C)==body){ ns=w; src_=pass+1; off_=o2; break; } } } }
      if(g_nrl<80){ g_nrl++; puts_("RELINKC census "); int_(ncen); puts_(" P "); hex_(P); puts_(" id "); int_(*(int*)(P+0x70)); puts_(" row "); int_(jr);
        if(jr>=0){ u32 B=g_perc[jr], os=g_aiSoldier[jr]; puts_(" oldSol "); hex_(os); puts_(" oldBody "); hex_(bodyOf(os)); puts_(" perc "); hex_(B);
          int bok = B && !IsBadReadPtr((void*)B,8) && *(u32*)B==0x936690u; puts_(" percOk "); int_(bok); if(bok){ puts_(" perc+4==inp "); int_(*(u32*)(B+4)==g_obj[jr]); } }
        puts_(" newSol "); hex_(ns); puts_(" scanSoldiers "); int_(nsol); if(src_){ puts_(src_==1?" via body+":" via player+"); hex_(off_); } flush_(); }
      if(jr>=0 && ns && ns!=g_aiSoldier[jr]){ g_aiSoldier[jr]=ns; g_relinkN[jr]++; g_rlDone++; continue; }
      if(jr<0 && ns && g_pkN>0 && g_pkRows>=PK_ROWS){ u32 in=pkFollow(ns,0);   /* v103h PICKUP */
        if(in>=0x10000 && !IsBadReadPtr((void*)in,0xE8) && *(u32*)in==g_inVt){ int k=idxOf(in), nw=0; u32 old=0;
          if(k<0 && g_nobj<MAXOBJ){ k=g_nobj++; g_obj[k]=in; nw=1; }
          if(k>=0){ old=g_aiSoldier[k]; g_isAI[k]=1; g_aiSoldier[k]=ns; if(!g_kind[k]) g_kind[k]=2; g_rowP[k]=P; g_pkDone++;
            if(g_pkLog++<80){ puts_("PICKUP census "); int_(ncen); puts_(" P "); hex_(P); puts_(" id "); int_(*(int*)(P+0x70)); puts_(" team "); int_(*(int*)(P+0xAC));
              puts_(nw?" new row ":" relinked row "); int_(k); puts_(" input "); hex_(in); puts_(" soldier "); hex_(ns); if(!nw){ puts_(" old "); hex_(old); } flush_(); }
            continue; } }
        else if(g_pkLog++<80){ puts_("PICKUP fail census "); int_(ncen); puts_(" id "); int_(*(int*)(P+0x70)); puts_(" soldier "); hex_(ns); puts_(" got "); hex_(in);
          puts_(" vt "); if(in>=0x10000 && !IsBadReadPtr((void*)in,4)) hex_(*(u32*)in); else puts_("-"); flush_(); } } }
    if(nlog<80){ nlog++; float *bp=(float*)(body+0xA4); puts_("UNREG census "); int_(ncen); puts_(" P "); hex_(P); puts_(" id "); int_(*(int*)(P+0x70)); puts_(" team "); int_(*(int*)(P+0xAC));
      puts_(" body "); hex_(body); puts_(" pos "); flt_(bp[0]); puts_(" "); flt_(bp[1]); puts_(" "); flt_(bp[2]); puts_(" seated "); int_(*(u32*)(P+0x64)!=*(u32*)(P+0x98));
      puts_(" seat "); hex_(*(u32*)(P+0x64)); puts_(" dead "); int_(dead); puts_(" t "); int_((int)(GetTickCount()/1000)); flush_(); } }
  puts_("CENSUS "); int_(ncen); puts_(" objs "); int_(nobj); puts_(" bodies "); int_(nb0); puts_("+"); int_(nb4); puts_(" noPlayer "); int_(nnp); puts_(" human "); int_(nh);
  puts_(" ai "); int_(nai); puts_(" lsnskip "); int_((int)g_lsnSkip); puts_(" ainull "); int_((int)g_aiNullA); puts_("/"); int_((int)g_aiNullB); puts_(" lzguard "); int_((int)g_lzGuard); puts_(" noarm "); int_((int)g_noArm); puts_(" nounit "); int_((int)g_noUnit); puts_(" areanull "); int_((int)g_areaNullA); puts_("/"); int_((int)g_areaNullB); puts_(" resvmoved "); int_((int)g_resvMoved); puts_(" ddrvW "); int_((int)g_ddrvW); puts_(" ddrvS "); int_((int)g_ddrvS); puts_("/"); int_((int)g_ddrvSF); puts_(" registered "); int_(nreg); puts_(" unreg "); int_(nun); puts_(" unregDead "); int_(nund); puts_(" regRows "); int_(nr); puts_(" brain "); int_(g_netCmds>0); puts_(" ejected "); int_(g_ejDone); puts_(" relinked "); int_(g_rlDone); puts_(" planReg "); int_((int)g_planReg); flush_(); }
/* v103zi FLY - per-frame plane autopilot (USER 2026-11-05 step 8: 'Lets do steps 1 & 2 together' = landing-craft ferry + plane controllers).
   WHY in the DLL [V]: the brain sees vehicles only in the 0.5 s 'vehs' poll (V rows carry position + forward, no up vector = no bank) and
   ctlWrite runs at the AI-tick cadence (0.05-0.4 s, REFERENCE 4.1); a plane rolls 40-47 deg/s and pitches 40-64 deg/s (vehcal s8t1) -> attitude
   must be held every frame from the live root matrix (m0-2 right, m4-6 up, m8-10 forward, m12-14 position; V-row getter vt[0x3C]).
   flyTick runs from poll() (called on every setInput = several times per frame on the main thread), gated to >= 8 ms (QPC).
   'fly i mode ms tx ty tz spd p1 p2 p3 tgt sr sp sy floor'  mode 0 off, 1 TAKEOFF, 2 FLYTO, 3 PURSUE (tgt = live root of the target vehicle),
   4 DIVE (bomb T). sr sp sy = learned signs of slots 2 (roll right), 1 (nose up), 0 (yaw right): +1 / -1, 0 unknown -> found here [D test
   pulses: pitch on the deck run, roll + yaw at a safe height]. floor = water level (height = y - max(terrain, floor)).
   p1/p2/p3: TAKEOFF vrot / sign-test speed / - ; FLYTO min height / max climb deg / bank max; PURSUE bullet speed / fire range / gate deg;
   DIVE release height over T / dive deg / approach height over T.
   Outputs [V slots REFERENCE + vehicles_bf1942 data]: 0 rudder (c_PIYaw), 1 elevator (c_PIPitch), 2 ailerons (c_PIRoll), 3 throttle, 8 guns,
   23 bombs (AltFire); written into the ctlx table (so ctlWrite / the setInput hook carry the same values) and straight into the input object,
   mask bits set (v102h rule: an unmasked slot is not carried). 'flyrep i' = state (the brain logs it); FLY lines on events (log file). */
#define FLYMAX 16
typedef struct { int k, mode, phase, have, cst, tries, fl, flips; u32 until, tph, tc0, tair, pfT, rfT, flipT, tgt, fireN, bombN, bombT, lastLog, noPlane, noseG;
  float tx,ty,tz, spd, p1,p2,p3, floorY, sg[3];
  long long qt; float px,py,pz, vx,vy,vz, f0x,f0y,f0z, u0x,u0y,u0z, r0x,r0y,r0z, bank0, p,q,r;
  float hd0, y0, c0, c1, out[4], thr, fire, bomb, h, bank, pit, gam, spdN, hd;
  long long tqt; float tpx,tpy,tpz, tvx,tvy,tvz; int thave; char note[24]; float tgy, gg; int stk, relN; u32 relMs; int sal, sfo; u32 salN; float thrM;   /* v107j: m the load flies from here */
  float tvp, tva; u32 tvt; int trev; int push; float mv5, mg, ay, av, ag, agate, arng; int amode, altOn, ext; int dog; float iR, iV, iY, tax, tay, taz, oax, oay, oaz, ovx, ovy, ovz; long long iqt, yqt;
  float vWs, vfp, afs; u32 vWt, vft; int lowR; u32 lbT; float hw, hpc; u32 pcTp, pcT; float pcY, pcLo, pcV, pcG, pcVy, pcQ, pcB; int rk; float rcL, ycL, rtS[4]; u32 dlT, dlP; int dlN, dlH; float dvV; } FLY;   /* v107a PULLCURVE: the pull-out under way */   /* v106x HARDTURN: lift turn rate at full elevator (deg/s at 55 m/s), last elevator */   /* v106s LOWRUN: this frame's low-run start */   /* v106o HELIFLOW: ramped wanted speed, last forward speed, filtered forward acceleration */   /* v106m DOGAIM */   /* v106l FWDWPN / STRAFEAIM */   /* v106i TAXI2: last signed taxi speed, its acceleration, when; last leg backwards */   /* v105y CCIP: target height, bomb gravity, stick size, released, hold ms */
static FLY g_fly[FLYMAX]; static u32 g_flyQpf, g_flyTicks, g_flyBad;
static float fclamp(float v,float a,float b){ return v<a?a:(v>b?b:v); }
static float fabsf_(float v){ return v<0?-v:v; }
static float fwrap(float a){ if(!(a>-1e5f && a<1e5f)) return 0.0f; while(a>180.0f) a-=360.0f; while(a<-180.0f) a+=360.0f; return a; }   /* NaN / huge -> 0 (no endless loop) */
static float fasind(float s){ s=fclamp(s,-1.0f,1.0f); return fatan2d(s, fsqrt(1.0f-s*s)); }
static float fcosd(float d){ if(!(d>-1e5f && d<1e5f)) return 1.0f; float x=d*0.0174532925f; while(x>3.14159265f) x-=6.2831853f; while(x<-3.14159265f) x+=6.2831853f; float x2=x*x;
  return 1.0f-x2*(0.5f-x2*(0.0416666667f-x2*(0.00138888889f-x2*0.0000248015873f))); }
static float fsind(float d){ return fcosd(90.0f-d); }
static int flySlot(int k,int make){ for(int s=0;s<FLYMAX;s++) if(g_fly[s].mode && g_fly[s].k==k) return s; if(!make) return -1;
  for(int s=0;s<FLYMAX;s++) if(!g_fly[s].mode){ FLY *f=&g_fly[s]; for(u32 j=0;j<sizeof(FLY);j++) ((u8*)f)[j]=0; f->k=k; return s; } return -1; }
/* v107h ROLLFIT (s8t508, USER 'shouldn't the self-auditor correct the bombers attacks on the howitzers?'). FACTS [V 3 replays of the USER's Amiens rounds joined to the DLL's FLY
   lines, 11000 samples; 236 bombs of 21 server rounds]: the biplanes answer full stick with 30-50 deg/s2 of roll and hardly any damping (0.3 1/s); the law's own damping
   (p / 90) is right for 120 and more. A Breguet 1 deg off its line rolled on to 47 deg the other way - |bank| over 45 in 58 % of the run-in ticks; bombs let go with the wings
   level fell 3 m aside (median), those let go banked 10-35 deg 16-22 m. NOW: the roll answer J of every plane TEMPLATE is measured in flight (least squares of
   p' + 0.4 p over the stick), the law brakes the roll by it (p / 35 at J 45 .. p / 90 from J 90 = as before) and leads the heading error by 0.5 s of the turn rate.
   Offline model with the measured planes (bombsim2.py): bombs within 12 m of the target Breguet 22 -> 85 % of the runs, Albatros 36 -> 88, Spad 69 -> 90, Caudron 73 -> 92;
   Stuka / agile planes unchanged. Switch rollfit. */
#define RJ_ROWS 48
#define RJ_J0 90.0f
#define RJ_DAMP 0.4f
#define RJ_KEEP 0.002f
/* only near straight flight counts [V w547]: in a tight turn (bank 40-58, q 11-35) a plane HOLDS aileron against the turn and does not roll; the Caudron's 46 deg/s2 were taken for 10-18, it banked 13 deg with its path 25 deg off the target */
#define RJ_BANK 40.0f
#define RJ_PULL 12.0f
static int g_rollFit=1; static u32 g_rollFitN; static struct { u32 tpl; float num, den; } g_rj[RJ_ROWS];
static int rjRow(u32 tpl,int make){ int j; if(!tpl) return -1; for(j=0;j<RJ_ROWS;j++){ if(g_rj[j].tpl==tpl) return j; if(!g_rj[j].tpl){ if(!make) return -1; g_rj[j].tpl=tpl; g_rj[j].num=RJ_J0*4.0f; g_rj[j].den=4.0f; return j; } } return -1; }
static float rjJ(u32 tpl){ int j=rjRow(tpl,0); return j<0 ? RJ_J0 : fclamp(g_rj[j].num/g_rj[j].den,10.0f,200.0f); }
/* v107h ROLLTURN (s8t508, switch rollturn). FACTS [V round w546, dives logged 5 times a second]: a Caudron's flight path turns by 0.26-0.37 deg the other way for every degree it rolls (Breguet 0.07, Albatros 0.06):
   rolling out of 26 deg of bank it turned on by 10 deg, passed the target's bearing with 11 deg of bank left and dropped 20 m beside it, every run. RULE [D]: each plane type measures its own share from
   windows of half a second (path turned minus g tan(bank)/v, against the bank change); the dive's bank counts half of it as already flown (model bombsim13: half 1.2 m sideways, none 3.4, all of it 4.7) */
#define RT_PRIOR 400.0f
#define RT_SHARE 0.5f
#define RT_MAX 0.5f
#define RT_WIN 0.5f
#define RT_RUD (-0.2f)
static int g_rollTurn=1; static u32 g_rollTurnN; static struct { float num, den; } g_rt[RJ_ROWS];
/* v107i QUICKROLL (s8t509, switch quickroll). FACTS [V 40 Caudron runs of w547 / w548 / w550, cside.py]: what misses sideways (median 12.5 m, Albatros 1 m) is there at the release, to 1 m: the path points 10-15 deg past the target, on the other side than at the
   dive's start. [V w548 11:44, 5 samples a second]: 37 deg of bank at the start took 3.5 s to come off with a quarter of the aileron, and the turn follows the bank 0.8 s late (fit over 1639 samples, R2 0.90). RULE [D]: a plane type with that lag (rtK under RT_RUD)
   rolls with the strength it has, damped to match, and counts QR_TH s of its turn and QR_FB of its bank as flown already. Model (roll3.py: real starts, matches the real misses at r 0.82, six variants of the plane): median 10 -> 1.6 m, within 8 m 40 -> 86 % */
#define QR_W 1.8f
#define QR_WMAX 2.4f
#define QR_TH 0.5f
#define QR_FB 0.08f
#define QR_KB 1.4f
static int g_quickRoll=1; static u32 g_quickRollN;
static void quickRoll(float J,float v,float e,float hr,float bank,float *eL,float *kb,float *rk,float *rd){   /* J: roll strength deg/s2 per full stick, hr: turn rate; -> error to fly, bank per deg of it, stick per deg of bank / per deg/s of roll */
  float W=QR_W*fsqrt(J/45.0f); if(W>QR_WMAX) W=QR_WMAX; *rk=3.0f*W*W/J; *rd=(3.0f*W-0.9f)/J; *kb=QR_KB*W*v/29.43f; *eL=e-QR_TH*hr-QR_FB*bank; }
/* v107j LEADBANK (s8t509, switch leadbank). FACTS [V w551 / w553 / w554: 4 rocket runs of the Spad, 49-72 m off, model leadbank2.py]: its dives start 15-25 deg off the target, and 2 deg of bank per deg of
   error turn a plane at 60 m/s only as fast as the target drifts to the side: 15.0 deg at the start, 17.7 at the end, bank 31 all the way. CCIP held the rockets back (25 m and more to the side) and let them
   go at the lowest point, 40-70 m behind the target. NOW: a quick roller more than LB_MIN deg off takes the bank whose arc meets the target line before the release point; below that the usual law. */
#define LB_MIN 6.0f
#define LB_J 90.0f
#define LB_K 1.15f
#define LB_MAX 55.0f
#define LB_ROOM 40.0f
static int g_leadBank=1; static u32 g_leadBankN;
static float leadBank(float J,float v,float e,float d,float thr){   /* J: roll strength, e: deg off, d: m to the target, thr: m the load flies; -> bank wanted (deg, 0 = the usual law) */
  float a=e<0.0f?-e:e, r=d-thr; if(J<LB_J || a<LB_MIN || v<25.0f || d<LB_ROOM) return 0.0f; if(a>60.0f) a=60.0f; if(r<LB_ROOM) r=LB_ROOM;
  r=fatan2d(LB_K*2.0f*v*v*fsind(a),9.81f*r); return r>LB_MAX?LB_MAX:r; }
static float rtK(u32 tpl){ int j=rjRow(tpl,0); return j<0 ? 0.0f : fclamp(g_rt[j].num/(g_rt[j].den+RT_PRIOR),-RT_MAX,0.0f); }
static void rtFeed(float *s,u32 tpl,float ph,float bank,float q,float v,float dt){   /* s: path, bank at the window's start, turn owed to the bank, its length (0 = none open) */
  int j; float db, d; if(v<18.0f || q>10.0f || q<-10.0f || bank>45.0f || bank<-45.0f || dt>0.12f || dt<=0.0f){ s[3]=0.0f; return; }
  if(s[3]<=0.0f){ s[0]=ph; s[1]=bank; s[2]=0.0f; s[3]=0.0001f; return; }
  s[2]+=57.3f*9.81f*fsind(bank)/fcosd(bank)/v*dt; s[3]+=dt; if(s[3]<RT_WIN) return;
  db=bank-s[1]; d=fwrap(ph-s[0])-s[2]; s[3]=0.0f; if((db<3.0f && db>-3.0f) || d>30.0f || d<-30.0f) return; j=rjRow(tpl,1); if(j<0) return;
  g_rt[j].num=g_rt[j].num*0.998f+db*d; g_rt[j].den=g_rt[j].den*0.998f+db*db; }
static void rjFeed(u32 tpl,float rc,float p,float dp){ int j; if(rc<0.3f && rc>-0.3f) return; if(dp>600.0f || dp<-600.0f) return; j=rjRow(tpl,1); if(j<0) return;
  g_rj[j].num+=rc*(dp+RJ_DAMP*p)-RJ_KEEP*g_rj[j].num; g_rj[j].den+=rc*rc-RJ_KEEP*g_rj[j].den; g_rollFitN++; }
/* v107h DROPLOAD (s8t508). FACTS [V relburst.py, 21 server rounds, 267 bombs]: 29 of 131 bombs of the Breguet / Albatros burst 0.13-0.6 s after the release on their OWN plane, 12 times
   the pilot died; every one was let go while the nose was still pushed down (q -12..-31 deg/s at 45-70 m/s: the plane falls away with v * q ~ 1 g, as fast as the bomb), none of ~70
   let go at the start of a pull-up. NOW: a bomb goes only while it leaves the plane with DL_SEP of its own fall (g * up + v * q); from DL_LEAD s before the release until the stick is out the
   nose is not pushed down any more; the wait ends after DL_WAIT ms. Switch dropload. */
#define DL_SEP 0.6f
#define DL_LEAD 0.35f
#define DL_WAIT 600u
/* the bomb's own fall away from the plane as a share of what a straight flight at this dive angle gives it: 1 = straight, below = the nose is pushed down. (A 70 deg dive has only cos 70 = 0.34 of g across the plane: measured against full g a Stuka would never be ready) */
static float dropLd(float gg,float u1,float v,float q){ float a=gg*(u1>0.2f?u1:0.2f); return a>0.1f ? (gg*u1+v*q*0.01745f)/a : 1.0f; }
static int g_dropLoad=1; static u32 g_dropLoadN;
/* v107h DIVEPOWER. FACTS [V Amiens server round w541 + 12 older ones, offline model bombsim7.py]: the dive idles the engine; a Stuka or Breguet gets faster all the same, the Caudron falls from 36 to 17-25 m/s: its ailerons answer half as well there,
   the bank turns it twice as fast, and it sinks too steeply: 173 bombs, 16-18 m sideways, up to 41 m short, swinging +-40 deg down to the release. RULE [D] (switch divepower): under DV_MIN m/s (or its speed at the dive start if that was lower) the engine
   comes on; with ROLLFIT the bank per degree of heading error follows what the ailerons can do (0.5 x sqrt(J/30) x speed / g, at most 2 as before), the damping too. Model: runs that drop 57 -> 100 %, within 12 m 10 -> 60 %; the other planes unchanged. 0 = idle */
#define DV_LATE_M 15.0f   /* v107h LATEBOMB (switch latebomb). [V 226 runs of 14 server rounds + w542]: the release waited for the sideways error to come under CCIP_CROSS_M with no limit on how far the impact point had already passed the target; the 15 long misses (25-82 m) had a sideways error of 24 m at the median = the limit itself */
/* v107h LATEBOMB (2). [V w541-w543, relpred.py: the impact reckoned at the release is right within 2 m]: 6 of 20 bombs of the Breguet / Albatros fell 20-28 m long with no error sideways:
   ordered 'dive 31 deg, release at 95 m' with the aim point 60 m up the path gets 21 deg steep, the release waited for 23 (0.75 x 31), was never armed and the bomb went at the floor. Armed from 12 deg on (or 0.75 x a flatter dive) */
#define SLIP_YK 8.0f
#define DV_ARM_DEG 12.0f
#define DV_MIN 32.0f
#define DV_PASS_MS 2000u   /* [V round w542 10:20-10:21]: a Caudron went on circling a target it had passed, 46 deg of bank, 30 m/s, 40 s long (with the idling engine it sank and broke off): beside or behind the plane 2 s after the dive start -> break off, come again */
#define DV_PASS_DEG 75.0f
static int g_divePower=1; static u32 g_divePowerN; static int g_lateBomb=1; static u32 g_lateBombN; static int g_slipAim=1; static u32 g_slipAimN; static int g_diveLog=0;
/* v107h SLIPAIM (switch slipaim). [V round w544, FLY fields ne / sl]: in the dive full rudder from 6 deg of nose error turns a Caudron's nose, not its path: path 22 deg off the target, nose 10, slip 12-15,
   bank 8 - the law saw the nose only and never banked enough: 18-35 m sideways. Now the bank follows the path's error and the rudder gives way to the slip. Planes that slip less than SLIP_DEG fly as before. */
#define SLIP_DEG 3.0f
static void flyLog(FLY *f,const char *ev){ int tp0=g_toPkt; g_toPkt=0; puts_("FLY "); int_(f->k); puts_(" m"); int_(f->mode); puts_(" ph"); int_(f->phase); puts_(" "); puts_(ev);
  puts_(" pos "); flt_(f->px); puts_(" "); flt_(f->py); puts_(" "); flt_(f->pz); puts_(" spd "); flt_(f->spdN); puts_(" h "); flt_(f->h); puts_(" bank "); flt_(f->bank); puts_(" pitch "); flt_(f->pit);
  puts_(" gam "); flt_(f->gam); puts_(" q "); flt_(f->q); puts_(" noseguard "); int_((int)f->noseG);   /* v104h */
  if(g_pullCurve && (f->mode==4 || f->mode==5)){ u32 st_=(f->k>=0 && f->k<g_nobj)?seatOf(f->k):0; puts_(" lk "); int_((int)(pcK(pcTpl(st_?vehRoot(st_):0))*10000.0f+0.5f)); }   /* v107a */
  if(g_rollFit && f->mode>=2 && f->mode<=5){ u32 sr_=(f->k>=0 && f->k<g_nobj)?seatOf(f->k):0; puts_(" rj "); int_((int)(rjJ(pcTpl(sr_?vehRoot(sr_):0))+0.5f)); if(f->mode==4){ puts_(" rt "); flt_(rtK(pcTpl(sr_?vehRoot(sr_):0))); }
    if(f->mode>=4){ puts_(" ne "); flt_(fwrap(fatan2d(f->tx-f->px,f->tz-f->pz)-f->hd)); puts_(" sl "); flt_(fwrap(fatan2d(f->vx,f->vz)-f->hd)); puts_(" rc "); flt_(f->rcL); if(g_diveLog && f->mode==4){ puts_(" yc "); flt_(f->ycL); puts_(" p "); flt_(f->p); puts_(" yr "); flt_(f->r); puts_(" tgt "); flt_(f->tx); puts_(" "); flt_(f->tz); } } }   /* v107h: nose off the target, path off the nose (+ = right), aileron */
  puts_(" signs "); int_((int)f->sg[0]); puts_(","); int_((int)f->sg[1]); puts_(","); int_((int)f->sg[2]);
  if(f->mode==6){ puts_(" ob "); flt_(f->gg>0.5f?f->tgy:0.0f); puts_(" obd "); int_(f->stk); puts_(" slow "); int_((f->fl&8)?1:0); puts_(" obguard "); int_((f->fl&16)?1:0); f->fl&=~16; }   /* v106h */
  if(f->mode==7){ puts_(" vf "); flt_(f->tvp); puts_(" acc "); flt_(f->tva); puts_(" want "); flt_(f->spd); puts_(" thr "); flt_(f->thr); }   /* v106i TAXI2 */
  puts_(" t "); int_((int)GetTickCount()); flush_(); g_toPkt=tp0; }
/* v107b ROCKET (s8t494). FACTS [V round 12-21 16:03 FH Alpenfestung + FH komet/Weapons.con]: 15 of 15 Komet take-offs stood still 45 s at full throttle ('DLL phase 0 spd 0.0'): the plane has no
   engine on the throttle; 'kometEngine' is a FireArms on c_PIAltFire (roundOfFire 20, magSize 2000, fireingForce 20 = thrust by recoil; its AI template: driveThrottleControl PIAltFire).
   The brain sends the thrust weapon's fire slot as the last fly argument (23; 0 = a plane with engines): the button is held while the throttle wants thrust, the seconds of thrust are reported
   ('rk' in flyrep, tenths; counted per bot and vehicle, so a new fly row goes on counting). Switch: the brain's rocketplane */
#define RK_ON 0.25f
static u32 g_rkVeh[256], g_rkT[256]; static float g_rkS[256];
static void rkOut(int k,FLY *f){ if(f->rk!=23) return; int on=f->thr>RK_ON; u32 t=GetTickCount(), st_=seatOf(k), v=st_?vehRoot(st_):0;
  if(k<256){ if((v && v!=g_rkVeh[k]) || (f->mode==1 && f->phase==0 && f->spdN<1.0f && g_rkS[k]>15.0f)){ g_rkVeh[k]=v; g_rkS[k]=0.0f; }   /* a new plane, also one at the old one's address */
    u32 d=t-g_rkT[k]; if(on && d<500u) g_rkS[k]+=(float)d*0.001f; g_rkT[k]=t; }
  f->bomb=on?1.0f:0.0f; f->bombT=t; f->altOn=0; }
static void flyOut(int k,FLY *f){   /* ctlx table + direct write, masks set */
  if(f->bomb>0 && f->mode!=4 && GetTickCount()-f->bombT>(f->relN>0?f->relMs:350u)) f->bomb=0.0f;   /* v106d: a held stick ends outside the dive too */
  rkOut(k,f);   /* v107b */
  u32 *mp=(u32*)(g_obj[k]+0xE0); *mp|=(1u<<0)|(1u<<1)|(1u<<2)|(1u<<3)|(1u<<8)|(1u<<23);
  g_xN[k]=4; g_xSlot[k][0]=0; g_xVal[k][0]=f->out[0]; g_xSlot[k][1]=1; g_xVal[k][1]=f->out[1]; g_xSlot[k][2]=2; g_xVal[k][2]=f->out[2]; g_xSlot[k][3]=23; g_xVal[k][3]=f->bomb;
  g_extThr[k]=f->thr; g_extFire[k]=f->fire; g_extLook[k]=0.0f; g_extLy[k]=0.0f; g_extUntil[k]=GetTickCount()+400u; g_cv[k].st=0;
  float *in=(float*)g_obj[k]; in[0]=f->out[0]; in[1]=f->out[1]; in[2]=f->out[2]; in[3]=f->thr; in[8]=f->fire; in[23]=f->bomb; }
static float pcNeed(float spd, float gam, float vy, float q, float bank, float k, float gEnd){ float a=(gam<0.0f?-gam:0.0f)+(q<0.0f?-q*PC_LAG_S:0.0f), sk=vy<0.0f?-vy:0.0f, ab=bank<0.0f?-bank:bank, w; if(a>85.0f) a=85.0f; if(spd<20.0f) spd=20.0f;
  w=k*spd-9.8f*fcosd(gam)/spd; if(w<PC_WMIN) w=PC_WMIN; return spd/w*(fcosd(gEnd<0.0f?gEnd:0.0f)-fcosd(a))+PC_LAG_S*sk+(ab>PULL_BANK_DEG?(ab-PULL_BANK_DEG)/PULL_ROLL_DS*sk:0.0f); }
static float pullCurve(float spd, float gam, float vy, float q, float bank, float k){ return pcNeed(spd,gam,vy,q,bank,k,0.0f); }
static float pcSolve(float spd, float gam, float vy, float q, float bank, float gEnd, float lost){ float lo=PC_KMIN, hi=PC_KMAX; int it; for(it=0;it<14;it++){ float m=0.5f*(lo+hi); if(pcNeed(spd,gam,vy,q,bank,m,gEnd)>lost) lo=m; else hi=m; } return 0.5f*(lo+hi); }
/* a pull-out is over (gEnd = the path angle it ended with): what it says about its plane type */
static void pcEnd(FLY *f, float gEnd){ float a=-f->pcG+(f->pcQ<0.0f?-f->pcQ*PC_LAG_S:0.0f), lost=f->pcY-f->pcLo, k0, k1, o; u32 tpl=f->pcTp; f->pcTp=0;
  if(!g_pullCurve || !tpl || a<PC_LEAST || fabsf_(f->pcB)>PC_BANK || lost<1.0f || (gEnd<-2.0f && gEnd<f->pcG+8.0f)) return;
  o=pcSolve(f->pcV,f->pcG,f->pcVy,f->pcQ,f->pcB,gEnd,lost); k0=pcK(tpl); k1=pcStep(k0,o,a,f->pcV); if(k1!=k0) pcSet(tpl,k1);
  { char nm[48]; int tp0=g_toPkt; g_toPkt=0; nm[0]=0; tplName(tpl,nm,47); puts_("PULLCURVE "); int_(f->k); puts_(" "); puts_(nm[0]?nm:"?"); puts_(" v "); int_((int)f->pcV); puts_(" gam "); int_((int)f->pcG); puts_(" q "); int_((int)f->pcQ); puts_(" lost "); int_((int)lost); puts_(" to gam "); int_((int)gEnd);
    puts_(" = lk "); int_((int)(o*10000.0f+0.5f)); puts_(": "); int_((int)(k0*10000.0f+0.5f)); puts_(" -> "); int_((int)(k1*10000.0f+0.5f)); flush_(); g_toPkt=tp0; } }
static void flyStop(int s,const char *why){ FLY *f=&g_fly[s]; int k=f->k; if(k>=0 && k<g_nobj){ g_xN[k]=0; g_extUntil[k]=0; g_extThr[k]=0; g_extFire[k]=0;
    float *in=(float*)g_obj[k]; if(!IsBadReadPtr(in,0x60)){ in[0]=in[1]=in[2]=in[3]=in[8]=in[23]=0.0f; } }
  flyLog(f,why); if((f->mode==4 || f->mode==5) && f->phase==2 && f->h<12.0f) pcEnd(f,f->gam);   /* v107a: into the ground */ f->mode=0; }
/* v106f HELI = fly mode 6 (s8t418, USER 2026-12-11 'Yes, build it': EoD helicopters were boarded and left - 'no clear 220 m run').
   FACTS [V EoD_Huey Objects.con / Physics.con]: plane physics; lift = HoverEngine (0/270/0 = up, c_PIThrottle, setAutomaticReset 1, rpm -150..150)
   + HoverEngineStatic (400..800, keeps its throttle); EngineRack RotationalBundle tilts the rotor +-20 deg on c_PIPitch / c_PIRoll (automatic
   reset, 100 deg/s) = the stick is a tilt POSITION; two TailEngines on c_PIYaw. Same slots as a plane (0 yaw, 1 pitch, 2 roll, 3 throttle, 8 fire).
   'fly i 6 ms tx ty tz spd p1 p2 p3 tgt sr sp sy floor': spd = top ground speed, p1 = least height over the ground ahead, ty = wanted height
   (raised to the least), p2 flags 1 LAND at (tx,tz), 2 HOLD a hover there, 16 tight gun runs (v106k; >> 8 = muzzle speed / 10), 4 ATTACK the point (tx,ty,tz) (tgt = live root of a target vehicle
   wins), p3 = most body tilt (deg). Phases: 0 lift-off, 1 sign tests in the hover (an unknown axis: raw pulse, the attitude change decides),
   2 flying, 3 landing descent, 4 landed (throttle off). Control [D, untested in a game]: wanted ground velocity -> wanted body pitch / bank
   (nose down = forward) -> stick by attitude error with rate damping; heading by the tail rotor; throttle tracks a wanted climb rate (the static
   engine integrates it). */
#define HELI_TEST_H 6.0f
#define HELI_FIRE_DEG 2.0f    /* v106g: was 3.5 / 450 m - 4 rockets from 320-350 m all 12-17 m off [V replay 20261211-133625]; the human fired at 44-88 m */
#define HELI_FIRE_M 200.0f
#define HELI_OB_CLR 10.0f     /* v106h: height over the highest obstacle top of the way ahead (brain) */
#define HELI_CLIMB_V 5.0f     /* v106h: the climb the speed limit plans with (m/s; the law climbs 6 at most) */
#define HELI_SLOW_MIN 6.0f    /* v106h: the speed limit never goes below this (m/s) */
#define HELI_YAW_MAX 30.0f    /* v106h: most yaw rate the tail rotor asks for (deg/s; 20 below 12 m/s) */
/* v106o HELIFLOW (s8t444; USER 2026-12-14 Charlie Don't Surf: 'Helicopters can be made to fly quicker, nimbler, and more efficiently. I notice they
   sometimes rock back and forth, and stop plus stall at waypoints. Further more, they should generally try and fly low to the ground and land as fast
   as possible (within reason)'). FACTS [V replay 20261214-205457, 10 Hz]: 392 pitch swings > 12 deg with half-periods of 1-4 s (mostly 2-3 s) - 113 in
   the 452 s between 8 and 20 m/s (one every 4 s), 152 in 1447 s above 20; 194 while the speed rose, 125 while it fell: the speed law (nose = -0.55 deg
   per m/s - 1.5 deg per m/s short of the wanted speed, no damping) overshoots each time the wanted speed jumps (lift-off, the obstacle speed limit
   on / off, a new goal). [V bf42brain.log HELIMODE]: the brain's round-the-point waypoints (s8t423 FLANKLZ) were sent as LANDINGS (p2 1): the law
   braked toward each one and steered by velocity inside 100 m. NOW, only when the brain sets p2 & 64 (switch heliflow; an older brain flies the
   v106n law): (1) the wanted speed rises at most HELI_ACC m/s2 and leads the forward speed by HELI_LEAD at most (falls at once), (2) the pitch law gets
   damping on the measured forward acceleration (HELI_DAMP deg per m/s2) and the speed-error term is held to +-14 deg, gain 1.2; the landing-approach
   law the same (gain 1.8 / 1.3, damping 1.2), (3) landings brake at 2.3 m/s2 (was 1.8), start down within 18 m below 5 m/s (was 15 / 4), sink
   3.2 / 2.0 / 1.0 m/s (was 2.5 / 1.5 / 0.8) and are down after 0.45 s still (hurry unchanged). p2 & 32 THRU (any brain): (tx,tz) is a point on the
   way - no braking toward it, no hover over it. [D, untested in a game] */
#define HELI_ACC 3.0f
#define HELI_LEAD 10.0f
#define HELI_DAMP 1.5f
/* v106p GLIDE (s8t445; USER 2026-12-14: 'I took a huey and flew it around showing low level flight for a transport heli and landing quickly. The AI
   heli's could be better'). FACTS [V replay 20261214-225052, scratchpad t445 heliuser.py; vnav ground]: the human's Huey - speed median 27-28 m/s, 10 % of
   the time under 10 m over the ground, from the last 20 m/s to touchdown 1-8 s over 9-70 m, from the last 25 m of height mostly 4-10 s, sinking up to
   5-12 m/s while still slowing (flare nose +10..+16); the bots' HueyT under v106o - median 19 m/s, 13-18 s from 25 m up, 6-13 s from 20 m/s: they braked,
   hovered at the brain's 15 m approach height and only then sank (descent within 18 m below 5 m/s, 3.2 / 2.0 / 1.0 m/s). NOW in the smooth mode (p2 & 64):
   inside HELI_GLIDE_M of a landing spot the wanted height follows a glide path (HELI_GLIDE_K x distance, at least HELI_GLIDE_MIN m; the obstacle floor of
   the way ahead still wins), sinking up to HELI_GLIDE_SINK m/s; the ground guard looks 1 s ahead down to 1.5 m on the glide (6 m / 2 s elsewhere); the
   landing brake is 3.0 m/s2 (hurry 3.3), the descent starts within 20 m below 6 m/s and sinks 4.0 / 2.5 / 1.2 m/s. [D, untested in a game] */
#define HELI_GLIDE_M 120.0f
#define HELI_GLIDE_K 0.22f
#define HELI_GLIDE_MIN 3.0f
#define HELI_GLIDE_SINK 6.0f
#define HELI_GLIDE_SINK_H 8.0f   /* v106q HURRY2 (USER 2026-12-15: "Helicopters, especially under fire, can still land quicker"; FACTS in brainlib/heli.py HURRY2) */
static void heliStep(FLY *f,int k,u32 tc,const float *P,const float *F,float hn,float fla){
  float vh=fsqrt(f->vx*f->vx+f->vz*f->vz), h=f->h, pit=f->pit, bank=f->bank, hd=f->hd; int fl_=(int)f->p2; int land=fl_&1, hold=fl_&2, atkP=fl_&4, hurry=fl_&8;   /* v106j HURRY: p2 & 8 = under fire, land fast */
  int thru=(fl_&32) && !land && !hold, smo=fl_&64, gld=smo && (fl_&128);   /* v106o HELIFLOW; v106p GLIDE = p2 & 128 (with 64) */
  float tilt=f->p3>3.0f?f->p3:20.0f, minH=f->p1>2.0f?f->p1:30.0f, vmax=f->spd>2.0f?f->spd:30.0f;
  float pitW=0.0f, bankW=0.0f, hdW=hd, vyW=0.0f, pc, rc, yc, thr; int ov[3]={0,0,0}; float ovv[3]={0,0,0}; f->fire=0.0f;
  float fh[3]={0.0f,0.0f,1.0f}, hr[3]={1.0f,0.0f,0.0f}; if(hn>0.05f){ fh[0]=F[0]/hn; fh[2]=F[2]/hn; hr[0]=fh[2]; hr[2]=-fh[0]; }
  int atk=0; float T[3]={f->tx,f->ty,f->tz}; (void)hold;
  if(f->tgt){ float *tm=callable(f->tgt,0x3C)?((GetMat)(*(u32**)f->tgt)[15])((void*)f->tgt):0; if(tm && !IsBadReadPtr(tm,64)){ T[0]=tm[12]; T[1]=tm[13]+1.0f; T[2]=tm[14]; atk=1; } }
  else if(atkP) atk=1;
  /* v106k GUNRUN (s8t429; USER 2026-12-12: 'I did some gun runs in a huey that you probably can learn from - how I kept the runs tight turned and was
     able to target multiple enemies quickly as opposed to one run and then flying far away before the next'). FACTS [V replay 20261212-112636]: the
     player's 23 passes came 9-12 s apart, 75-200 m round the enemies, 8-30 m/s at 20-35 m over the ground, nose -10..-36 deg, opened at 50-140 m,
     turns of 70-180 deg between passes at up to 41-55 deg/s; the bots' law turned 30 deg/s at most, aimed the nose at the target itself (the
     rockets carry the helicopter's own speed: ~3-5 m long at 100 m) and trailed it by 2-8 deg, so 1-3 rockets left per run. NOW (attack with
     p2 & 16; p2 >> 8 = muzzle speed / 10): the nose leads by the relative motion and the rocket's drop, its apparent motion is added to the turn and pitch
     rates, bank to 45 deg, yaw to 45 deg/s, speed kept in the turn, fire inside 160 m. Offline model: a pass every ~8 s, rockets ~4 m off. [D] */
  int gr = atk && (fl_&16); float mvR=(float)((fl_>>8)&0xFF)*10.0f; if(mvR<50.0f) mvR=200.0f; float Aim[3]={T[0],T[1],T[2]}, wH=0.0f, wV=0.0f;
  if(gr){ if(f->tgt){ u32 dtm=tc-f->tvt; if(f->tvt==0 || dtm>1000u || !f->thave){ f->thave=1; f->tvt=tc; f->tpx=T[0]; f->tpy=T[1]; f->tpz=T[2]; f->tvx=f->tvy=f->tvz=0.0f; }
      else if(dtm>=100u){ float s_=1000.0f/(float)dtm; f->tvx=0.5f*f->tvx+0.5f*fclamp((T[0]-f->tpx)*s_,-40.0f,40.0f); f->tvz=0.5f*f->tvz+0.5f*fclamp((T[2]-f->tpz)*s_,-40.0f,40.0f); f->tvt=tc; f->tpx=T[0]; f->tpy=T[1]; f->tpz=T[2]; } }
    else { f->thave=0; f->tvx=f->tvz=0.0f; }
    float Gx=T[0]-P[0], Gy=T[1]-P[1], Gz=T[2]-P[2], gh=fsqrt(Gx*Gx+Gz*Gz), g3=fsqrt(gh*gh+Gy*Gy), n_=gh>5.0f?gh:5.0f; float rx=f->tvx-f->vx, rz=f->tvz-f->vz, ry=-f->vy;
    float tf=g3/mvR; if(tf>1.2f) tf=1.2f; Aim[0]=T[0]+rx*tf; Aim[1]=T[1]+ry*tf+7.36f*tf*tf; Aim[2]=T[2]+rz*tf;
    wH=fclamp((rx*Gz-rz*Gx)/(n_*n_)*57.3f,-45.0f,45.0f); wV=fclamp((ry*n_-Gy*(rx*Gx+rz*Gz)/n_)/(n_*n_+Gy*Gy)*57.3f,-25.0f,25.0f); }
  float Dx=T[0]-P[0], Dz=T[2]-P[2], dh=fsqrt(Dx*Dx+Dz*Dz); float yW=(f->ty>fla+minH)?f->ty:fla+minH;
  if(f->phase>=3 && !land){ f->phase=0; flyLog(f,"heli lift (no landing ordered)"); }
  if(f->phase==4 && dh>30.0f){ f->phase=0; flyLog(f,"heli lift (new goal)"); }
  if(f->phase==0){ vyW=3.0f; hdW=hd;
    if(h>=HELI_TEST_H){ f->phase=1; f->cst=0; f->tries=0; f->tph=tc; f->tair=tc; flyLog(f,"heli airborne"); } }
  else if(f->phase==1){   /* hover at the test height; an unknown axis gets a raw pulse */
    float yT=fla+(HELI_TEST_H+6.0f); vyW=fclamp((yT-P[1])*0.5f,-3.0f,3.0f);
    int ax=f->sg[1]==0?1:(f->sg[0]==0?0:(f->sg[2]==0?2:-1));   /* 1 pitch, 0 roll, 2 yaw (index into ov) */
    if(ax<0){ f->phase=2; f->tph=tc; flyLog(f,"heli ready"); }
    else { u32 el=tc-f->tph; float amp=f->tries>=1?1.0f:0.6f; float cur=ax==1?pit:(ax==0?bank:hd);
      /* v106g: the pulse waits for the yaw rate to settle too, and the rate it started with is taken off the change (a heli still turning
         read its own turn as the answer) */
      if(f->cst==0){ if(el>=900 || (fabsf_(f->q)<8.0f && fabsf_(f->p)<8.0f && fabsf_(f->r)<8.0f && el>=300)){ f->cst=1; f->tph=tc; f->c0=cur; f->c1=ax==1?f->q:(ax==0?f->p:f->r); } }
      else if(f->cst==1){ int o=ax==1?1:(ax==0?0:2); ov[o]=1; ovv[o]=amp;
        if(el>=(ax==2?400u:350u)){ float d=fwrap(cur-f->c0)-f->c1*(float)el*0.001f; f->cst=0; f->tph=tc; float th_=ax==2?2.0f:1.0f;
          if(d>th_ || d<-th_){ float s=d>0?1.0f:-1.0f; if(ax==1) f->sg[1]=s; else if(ax==0) f->sg[0]=s; else f->sg[2]=s;
            flyLog(f,ax==1?"heli pitch sign found":(ax==0?"heli roll sign found":"heli yaw sign found")); f->tries=0; }
          else { f->tries++; flyLog(f,"heli sign test unclear");
            if(f->tries>=3){ if(ax==1) f->sg[1]=1.0f; else if(ax==0) f->sg[0]=1.0f; else f->sg[2]=1.0f; f->tries=0; flyLog(f,"heli sign assumed +1"); } } } } } }
  else {   /* 2 fly / 3 land */
    /* v106g HUMAN TEMPLATE (s8t420; USER 2026-12-11: 'bots couldn't figure out how to fly the huey. I did a quick run with the huey to give a
       template on how its done - flying, fighting, and landing'). FACTS [V replay 20261211-133625, the human's Huey 150-254 s]: cruise 28-33 m/s
       at nose -15..-25 deg, 20-30 m over the ground, throttle held up; turns BANKED 13-56 deg (tail-rotor taps move the nose only +-7 deg/s);
       rocket runs from 24-30 m up at 44-88 m, nose -18..-30 deg, ~30 m/s; landing: in at 23 m/s, flare nose +13..+30 deg from 17 to 1 m/s at
       ~22 m, hover, turn, sink 2-4 m/s with the static engine kept at 760-800 rpm. The bot Mi4A [V same replay 74-303 s] spun (heading rate 34
       deg/s mean): bank turns it hard (bank +10 -> +22 deg/s, +20 -> +35; the Huey -30 -> -13) and the v106f law banked against SIDEWAYS speed,
       which turned the nose, which made new sideways speed; its tail rotor at +-100 rpm moved the nose < 2 deg/s; its height was the brain's
       absolute ty (90-110 m over the valley); the bot Huey's throttle law (x 0.4 to -1) wound the static engine 800 -> 430 rpm and it sank 7.4
       m/s at 9 m. NOW [D, untested in a game]: POINT AND GO - the nose is turned to the goal by BANK (heading error x 0.5 - yaw rate x 0.5, at
       most 30 deg at speed, 10 slow) and the tail rotor; pitch sets the FORWARD speed (trim -0.55 deg per m/s, -1.5 deg per m/s short of it,
       nose up to +25 to brake); sideways speed is only trimmed over the goal (bank <= 8, minus 0.3 x yaw rate); height = the ground ahead + p1
       while more than 150 m out; climb 6 m/s, sink 4; the throttle never below -0.35 in the air; attack = a gun run (nose on the target inside
       220 m, fire inside HELI_FIRE_M, pull up inside 40 m). */
    /* v106h TREES + CLIMB (s8t421; USER 2026-12-11: 'The helicopters need to be aware of trees so they can avoid crashing into them (they crashed a
       few times hitting trees this past run)'). FACTS [V replay 20261211-142312 + BF42AI.log]: both slicks flew into palms on rising ground at
       25-28 m/s - (1176,773) y 72-80 (palm top 78.6), (1247,711) y 92 (palm top 91.9) - climbing 4.5-5 m/s while the ground 1-3 s ahead (all the
       DLL saw) rose faster; the brain knew no tree on EoD (vegetation.con). The armed Huey's hold 15 m past its point turned the nose round at full
       tail rotor and overshot 160 deg (heading rate ~60 deg/s). NOW [D]: (1) the brain sends the highest obstacle top (terrain, trees, buildings)
       of the way ahead and its distance (fly fields tgy = top y, gg = 1, stk = metres): the height is at least that + HELI_OB_CLR; (2) the speed is
       held to what a HELI_CLIMB_V climb can clear - for that obstacle and for the terrain 40-240 m along the way (HELI_SLOW_MIN at least), which
       flares the nose up before a rising tree line as the human did; (3) the tail rotor flies a yaw RATE (heading error x 0.8, at most HELI_YAW_MAX
       deg/s, 20 near the point), not a heading; (4) a hold point is hovered within 35 m (no turn-round for a few metres). */
    float obY = (f->gg>0.5f) ? f->tgy : -1e9f, obD = (float)f->stk;
    /* v106k LANDIN (s8t429). FACT [V BF42AI.log 'heli tick' 2026-12-12 11:45:03-11:46:46]: a Huey sent to land circled the spot 103 s at 22 m, 13 m/s,
       bank 30 (its tightest turn), until it was sent elsewhere; 12 of 16 landing flights of the round ended without a descent. The point-and-go law
       cannot reach a point inside its own turning circle. NOW [D]: within 100 m of a landing spot the velocity itself is steered (as over a hold point),
       whatever way the nose points, with more tilt allowed. Offline with this code: 0 of 30 landed before, all 30 now. */
    int lin=land && !atk && f->phase==2 && dh<100.0f;
    int hov=!atk && !thru && (dh<12.0f || f->phase==3 || (hold && dh<35.0f) || lin);   /* v106o: a THRU point is never hovered over */
    /* v106j HURRY (s8t424; USER 2026-12-11: 'if a helicopter is under fire attempting to land it's passengers, it should try and land faster'.
       FACT [V this function]: the landing flew in at 1.8 m/s2 braking, began the descent only within 15 m at < 4 m/s, sank 2.5 / 1.5 / 0.8 m/s
       below 8 / 3.5 m and called itself down after 0.6 s still - ~16 s from 28 m. NOW [D]: with p2 & 8 (the brain: hit in the last seconds or a
       landing zone in enemy sight) it brakes at 2.6 m/s2, starts down within 20 m at < 6 m/s, sinks 4.5 / 2.8 / 1.4 m/s (5 in the approach) and is
       down after 0.3 s still - ~7 s from 15 m */
    float vW; if(atk || thru) vW=vmax; else { vW=fsqrt(2.0f*(hurry?(gld?3.3f:2.6f):(gld?3.0f:(smo?2.3f:1.8f)))*dh); { float l_=dh*(hurry?0.5f:(gld?0.5f:(smo?0.42f:0.35f))); if(l_<vW) vW=l_; } if(vW>vmax) vW=vmax; }   /* v106o: THRU flies on; landings brake harder; v106p 3.0 / 3.3 */
    int glide = gld && land && !atk && f->phase==2 && dh<HELI_GLIDE_M;   /* v106p GLIDE */
    float e=gr ? fwrap(fatan2d(Aim[0]-P[0],Aim[2]-P[2])-hd) : fwrap(fatan2d(Dx,Dz)-hd), ae=fabsf_(e);
    if(!hov){ float fk = ae<60.0f ? 1.0f : (ae<120.0f ? 1.0f-(ae-60.0f)*(0.8f/60.0f) : 0.2f); if(gr && fk<0.45f) fk=0.45f; vW*=fk; }   /* banked turns at speed (the human); a goal behind -> slow, turn, go */
    if((!hov || lin) && f->phase==2){ float lim=vW, ux=dh>1.0f?Dx/dh:fh[0], uz=dh>1.0f?Dz/dh:fh[2];
      if(obY>-1e8f && obD>1.0f){ float nd=obY+HELI_OB_CLR-P[1]; if(nd>2.0f){ float vl=HELI_CLIMB_V*obD/nd; if(vl<lim) lim=vl; } }
      { float d_; for(d_=40.0f; d_<=240.0f; d_+=50.0f){ if(d_>dh+20.0f) break; float t2=-1e9f; terrH(P[0]+ux*d_, P[2]+uz*d_, &t2); float nd=t2+minH-P[1]; if(nd>2.0f){ float vl=HELI_CLIMB_V*d_/nd; if(vl<lim) lim=vl; } } }
      if(lim<HELI_SLOW_MIN) lim=HELI_SLOW_MIN; if(lim<vW){ vW=lim; f->fl|=8; } else f->fl&=~8; }
    float vf=f->vx*fh[0]+f->vz*fh[2];
    if(smo){ u32 dta=tc-f->vft; if(f->vft==0 || dta>1000u){ f->vft=tc; f->vfp=vf; f->afs=0.0f; }   /* v106o: forward acceleration over >= 100 ms, filtered */
        else if(dta>=100u){ f->afs=0.6f*f->afs+0.4f*fclamp((vf-f->vfp)*1000.0f/(float)dta,-10.0f,10.0f); f->vfp=vf; f->vft=tc; }
      if(!hov && !atk && f->phase==2){ float dt_=(f->vWt && tc-f->vWt<500u)?(float)(tc-f->vWt)*0.001f:0.0f; if(f->vWs>vf+HELI_LEAD) f->vWs=vf+HELI_LEAD;
        { float b_=f->vWs>vf?f->vWs:vf; if(vW>b_+HELI_ACC*dt_) vW=b_+HELI_ACC*dt_; } f->vWs=vW; }   /* v106o: the wanted speed ramps up, falls at once */
      else f->vWs=vf;
      f->vWt=tc; }
    if(hov){ float ux=dh>0.5f?Dx/dh:0.0f, uz=dh>0.5f?Dz/dh:0.0f; float ex=ux*vW-f->vx, ez=uz*vW-f->vz; float ef=ex*fh[0]+ez*fh[2], er=ex*hr[0]+ez*hr[2];
      float lp=lin?18.0f:12.0f, lb=lin?15.0f:8.0f; pitW = smo ? -fclamp(ef*(lin?1.8f:1.3f) - 1.2f*f->afs,-lp,lp) : -fclamp(ef*(lin?2.5f:1.5f),-lp,lp); bankW=fclamp(er*(lin?2.0f:1.0f) - f->r*0.3f,-lb,lb); hdW=hd; }   /* v106k lin; v106o damped */
    else { float bm = vh>10.0f ? 30.0f : 10.0f; hdW=fatan2d(Dx,Dz);
      pitW = smo ? fclamp(-(0.55f*vW + fclamp(1.2f*(vW-vf) - HELI_DAMP*f->afs, -14.0f, 14.0f)), -tilt, tilt<25.0f?tilt:25.0f)   /* v106o: damped, held */
                 : fclamp(-(0.55f*vW + 1.5f*(vW-vf)), -tilt, tilt<25.0f?tilt:25.0f); bankW=fclamp(0.5f*e - 0.5f*f->r, -bm, bm);
      if(gr && dh>=40.0f){ bm = vh>10.0f ? 45.0f : 20.0f; bankW=fclamp(1.4f*e + 0.45f*wH - 0.3f*(f->r-wH), -bm, bm); } }   /* v106k */
    float yG = (dh>150.0f && !atk) ? fla+minH : yW;
    if(glide){ float gl_=fla+(dh*HELI_GLIDE_K>HELI_GLIDE_MIN?dh*HELI_GLIDE_K:HELI_GLIDE_MIN); if(gl_<yG) yG=gl_; }   /* v106p: down the glide path */
    int obFlat = glide && obY>-1e8f && obY < fla+3.0f;   /* v106p: on the glide an 'obstacle' no higher than the ground here is the ground (the brain sends the highest point) */
    if(obY>-1e8f && f->phase==2 && yG<obY+(obFlat?2.0f:HELI_OB_CLR)) yG=obY+(obFlat?2.0f:HELI_OB_CLR);   /* v106h: over the trees / buildings of the way ahead */
    vyW=fclamp((yG-P[1])*(glide?0.7f:0.5f),glide?(hurry?-HELI_GLIDE_SINK_H:-HELI_GLIDE_SINK):(hurry?-5.0f:-4.0f),6.0f);   /* v106q HURRY2: 8 m/s on the glide under fire */
    if(atk){ float gA=fatan2d(Aim[1]-P[1], dh>1.0f?dh:1.0f);
      if(dh<40.0f){ pitW=8.0f; if(vyW<5.0f) vyW=5.0f; }   /* over it: pull up, the brain turns away */
      else if(dh<220.0f && ae<45.0f) pitW=fclamp(gA,-35.0f,5.0f); }   /* nose on the target */
    if(f->phase==2 && land && dh<(hurry?20.0f:(gld?20.0f:(smo?18.0f:15.0f))) && vh<(hurry?(gld?8.0f:6.0f):(gld?6.0f:(smo?5.0f:4.0f)))){ f->phase=3; f->tph=tc; flyLog(f,hurry?"heli descent (hurry)":"heli descent"); }
    if(f->phase==3){ vyW = hurry ? (gld ? (h>8.0f ? -6.0f : (h>3.5f ? -4.0f : -2.0f)) : (h>8.0f ? -4.5f : (h>3.5f ? -2.8f : -1.4f))) :   /* v106q HURRY2 */ gld ? (h>8.0f ? -4.0f : (h>3.5f ? -2.5f : -1.2f)) : smo ? (h>8.0f ? -3.2f : (h>3.5f ? -2.0f : -1.0f)) : (h>8.0f ? -2.5f : (h>3.5f ? -1.5f : -0.8f));   /* v106o smo; v106p 4.0 / 2.5 / 1.2 */
      if(dh>25.0f){ f->phase=2; flyLog(f,"heli descent drifted - again"); }
      else if(h<3.0f && fabsf_(f->vy)<(hurry?(gld?1.0f:0.6f):(smo?0.5f:0.4f))){ if(!f->cst){ f->cst=1; f->tph=tc; } else if(tc-f->tph>(hurry?300u:(smo?450u:600u))){ f->phase=4; f->cst=0; flyLog(f,"heli landed"); } }
      else f->cst=0; }
    if(f->phase==2 && P[1]+f->vy*(glide?1.0f:2.0f) < fla+(glide?1.5f:6.0f)){ if(vyW<4.0f) vyW=4.0f; pitW*=0.3f; bankW*=0.3f; }   /* ground guard (v106p: 1.5 m / 1 s on the glide) */
    if(f->phase==2 && obY>-1e8f && !obFlat && obD < vh*2.5f+15.0f && P[1]+f->vy*2.0f < obY+3.0f){ if(vyW<5.0f) vyW=5.0f; if(pitW<10.0f) pitW=10.0f; bankW*=0.3f; f->fl|=16; } }   /* v106h obstacle guard: tree line close and not over it -> brake and climb */
  if(f->phase==4){ pitW=0.0f; bankW=0.0f; hdW=hd; }
  if(fabsf_(bank)>(gr?60.0f:50.0f) || fabsf_(pit)>45.0f){ pitW=0.0f; bankW=0.0f; if(vyW<0.0f) vyW=0.0f; }   /* attitude guard */
  pc=fclamp((pitW-pit)/12.0f - f->q/40.0f,-1.0f,1.0f); rc=fclamp((bankW-bank)/12.0f - f->p/40.0f,-1.0f,1.0f);
  { float ym=(f->phase>=2 && (fabsf_(f->vx)+fabsf_(f->vz))<12.0f) ? 20.0f : HELI_YAW_MAX; float rW=fclamp(fwrap(hdW-hd)*0.8f,-ym,ym); yc=fclamp((rW-f->r)/25.0f,-1.0f,1.0f); }   /* v106h: a yaw RATE (no 160 deg overshoot) */
  if(gr && f->phase==2 && dh>=40.0f){ float ym=vh<12.0f?40.0f:45.0f, rW=fclamp(2.5f*fwrap(fatan2d(Aim[0]-P[0],Aim[2]-P[2])-hd)+wH,-ym,ym); yc=fclamp((rW-f->r)/15.0f,-1.0f,1.0f);   /* v106k */
    if(dh<220.0f && fabsf_(fwrap(fatan2d(Aim[0]-P[0],Aim[2]-P[2])-hd))<45.0f && fabsf_(pit)<45.0f && P[1]+f->vy*2.0f>=fla+6.0f) pc=fclamp((pitW-pit)/5.0f+(wV-f->q)/25.0f+wV/70.0f,-1.0f,1.0f); }
  thr = f->phase==4 ? -1.0f : fclamp((vyW-f->vy)*0.35f, (f->phase==3 && h<1.5f) ? -1.0f : -0.35f, 1.0f);   /* v106g: never wind the static engine down in the air */
  if(f->phase==0){ pc=fclamp(-f->q/45.0f - pit/20.0f,-1,1); rc=fclamp(-f->p/45.0f - bank/20.0f,-1,1); yc=0.0f; }   /* level lift-off (signs unknown -> 0 below) */
  if(atk && f->phase==2 && h>6.0f && dh>=40.0f){ float Ax=Aim[0]-P[0], Ay=Aim[1]-P[1], Az=Aim[2]-P[2]; float dist=fsqrt(Ax*Ax+Ay*Ay+Az*Az); float df_=(Ax*F[0]+Ay*F[1]+Az*F[2])/(dist+1e-6f);
    float off=fatan2d(fsqrt(fclamp(1.0f-df_*df_,0.0f,1.0f)),df_); float gate=fatan2d(3.5f,dist>1.0f?dist:1.0f); if(gate<(gr?1.5f:HELI_FIRE_DEG)) gate=gr?1.5f:HELI_FIRE_DEG;
    if(off<gate && dist<(gr?160.0f:HELI_FIRE_M)){ f->fire=1.0f; f->fireN++;
      if(f->av>0.0f && dist<(f->arng>20.0f?f->arng:(gr?160.0f:HELI_FIRE_M))){ f->bomb=1.0f; f->bombT=tc; f->altOn=1; f->bombN++; } } }   /* v106q HELIALT: the pilot's slot 23 weapon with the guns (brain 'fly' av > 0) */
  if(f->altOn && tc-f->bombT>100u){ f->altOn=0; f->bomb=0.0f; }   /* v106q: released 100 ms after the last gated tick */
  f->gam=vh;   /* flyrep 'gam' carries the ground speed in mode 6 */
  f->out[2] = ov[0] ? ovv[0] : (f->sg[0]!=0 ? rc*f->sg[0] : 0.0f);
  f->out[1] = ov[1] ? ovv[1] : (f->sg[1]!=0 ? pc*f->sg[1] : 0.0f);
  f->out[0] = ov[2] ? ovv[2] : (f->sg[2]!=0 ? yc*f->sg[2] : 0.0f);
  f->thr=thr; flyOut(k,f);
  if(tc-f->lastLog>2000){ f->lastLog=tc; flyLog(f,"heli tick"); } }
/* v106g TAXI = fly mode 7 (s8t420; USER 2026-12-11: 'A US bot got in a plane and crashed it into the plane in front of him, instead of
   maneuvering around it and taking off. I also did a little showcase with an American fighter jet showing how to taxi to the runway and then
   take off'). FACTS [V replay 20261211-133625, the human's F4 270-288 s]: from its stand (1410,67) heading 0 it rolled north 8-10 m/s on part
   throttle (engine 0-7000 of 10000 rpm, on and off) for ~35 m, turned right 0 -> 90 deg in ~5.5 s at 8-12 m/s (radius ~38 m) onto the strip
   (1441,139), then full throttle, lift-off at ~42 m/s 130 m on. 'fly i 7 ms tx ty tz spd p1 ...': roll on the ground to (tx,tz) at spd m/s at
   most (default 9), p1 = arrival radius (default 6 m), p2 & 2 = pass through (no braking); steering by the rudder (yaw slot; an unknown yaw sign -> one rolling test pulse, the
   heading change decides), throttle on / hold / off on the speed (a plane's throttle winds its engine up / down), 'there' -> throttle off.
   The brain sends the next point of its route (brainlib/air.py TAXI). [D] */
/* v106i TAXI2 (s8t422; USER 2026-12-11: 'The bots tried to taxi in an allied jet but failed and blew up as he clipped an empty plane. I
   believe he was flying the F4. I gave an example of how to taxi around said empty plane'). FACTS [V replay 20261211-145649 + BF42AI.log
   'FLY .. m7 taxi tick']: the F4s rolled 15.5 / 17.7 m/s on a 9 m/s taxi (full throttle until 8 m/s, then 'hold' kept the wound-up jet
   pushing); at full rudder they turned on a ~20 m radius at 2-9 m/s and could not make the route's corners (one circled its point 30 s);
   three pilots died the moment their F4 touched a parked Skyraider / SR71; the human backed his F4 up ~6 m (engine to -2000 rpm, 2.5-4.6
   m/s backwards) and then rolled round the Skyraider's tail side. NOW: the speed is held on the SIGNED ground speed along the nose and the
   throttle leads it by the measured acceleration (TAXI_LEAD_S); spd < 0 = back up STRAIGHT (rudder centred) until (tx,tz) is reached along
   the hull line, at |spd| m/s; p2 & 4 = brake to a stand and hold there (the brain's guard). [D] */
#define TAXI_LEAD_S 1.5f
static void taxiStep(FLY *f,int k,u32 tc,const float *P){
  float hd=f->hd, sh=fsind(hd), ch=fcosd(hd); int ov=0; float ovv=0.0f;
  float vh=f->vx*sh+f->vz*ch;   /* v106i: signed speed along the nose (+ forward) */
  { u32 dtm=tc-f->tvt; if(f->tvt==0 || dtm>1000u){ f->tva=0.0f; f->tvp=vh; f->tvt=tc; } else if(dtm>=40u){ float a=(vh-f->tvp)/((float)dtm*0.001f); f->tva=0.7f*f->tva+0.3f*fclamp(a,-8.0f,8.0f); f->tvp=vh; f->tvt=tc; } }
  int rev=f->spd<-0.1f, hold=(((int)f->p2)&4)!=0; float vmax=rev ? -f->spd : (f->spd>1.0f?f->spd:9.0f), rA=f->p1>1.0f?f->p1:6.0f;
  if(rev!=f->trev){ f->trev=rev; f->phase=0; }
  int thru=((int)f->p2)&2;   /* p2 & 2 = a route point passed through (no braking, no 'there') */
  float Dx=f->tx-P[0], Dz=f->tz-P[2], dh=fsqrt(Dx*Dx+Dz*Dz); float e=fwrap(fatan2d(Dx,Dz)-hd), ae=fabsf_(e), vW, yc, thr; f->fire=0.0f;
  float al=Dx*sh+Dz*ch;   /* the target along the hull line (+ ahead) */
  if(hold) f->phase=1;
  else if(rev){ if(f->phase==0 && al>-0.8f){ f->phase=1; flyLog(f,"taxi back there"); } else if(f->phase==1 && al<-3.0f) f->phase=0; }
  else if(thru) f->phase=0; else if(f->phase==0 && dh<rA){ f->phase=1; flyLog(f,"taxi there"); } else if(f->phase==1 && dh>rA*2.0f) f->phase=0;
  if(f->phase==0 && rev){ float br=fsqrt(2.0f*0.8f*(-al>0.0f?-al:0.0f))+0.8f; vW=-(vmax<br?vmax:br); }
  else if(f->phase==0){ vW = ae<15.0f ? vmax : (ae<45.0f ? vmax*0.75f : (vmax<5.0f?vmax:5.0f)); if(!thru){ float br=fsqrt(2.0f*1.0f*(dh>rA?dh-rA:0.0f))+2.0f; if(br<vW) vW=br; } }
  else vW=0.0f;
  yc = rev ? 0.0f : fclamp(e/12.0f - f->r/40.0f,-1.0f,1.0f);   /* backing up: rudder centred */
  if(f->sg[2]==0 && !rev){ yc=0.0f;   /* yaw sign unknown: raw +1 for 0.6 s while rolling >= 3 m/s, the heading change (less the turn it had) decides */
    if(vh>=3.0f && f->tries<3){ if(f->cst!=40){ f->cst=40; f->tph=tc; f->c0=hd; f->c1=f->r; } u32 el=tc-f->tph; ov=1; ovv=1.0f;
      if(el>=600){ float d=fwrap(hd-f->c0)-f->c1*0.6f; f->cst=0; ov=0; f->tries++;
        if(d>2.0f){ f->sg[2]=1.0f; flyLog(f,"taxi yaw sign +1"); } else if(d<-2.0f){ f->sg[2]=-1.0f; flyLog(f,"taxi yaw sign -1"); } else flyLog(f,"taxi yaw test unclear"); } } }
  { float vp=vh+f->tva*TAXI_LEAD_S;   /* v106i: the throttle leads the speed (a jet's engine winds up / down slowly) */
    if(vW==0.0f) thr = vh>0.3f ? -1.0f : (vh<-0.3f ? 1.0f : 0.0f);
    else if(vW>0.0f) thr = (vp<vW-0.7f && vh<vW-0.3f) ? 1.0f : ((vp>vW+0.3f || vh>vW+1.0f) ? -1.0f : 0.0f);
    else thr = (vp>vW+0.7f && vh>vW+0.3f) ? -1.0f : ((vp<vW-0.3f || vh<vW-1.0f) ? 1.0f : 0.0f); }
  f->gam=vh; f->out[2]=0.0f; f->out[1]=0.0f; f->out[0] = ov ? ovv : (f->sg[2]!=0 ? yc*f->sg[2] : 0.0f);
  f->thr=thr; flyOut(k,f);
  if(tc-f->lastLog>2000){ f->lastLog=tc; flyLog(f,"taxi tick"); } }
/* v106l STRAFEAIM + FWDWPN (s8t434; USER 2026-12-12: 'Most tanks still seem to miss their targets, same with planes'). FACTS [V replay 20261212-172633 +
   BF42AI.log]: (a) 6 of 10 gun runs on ground targets fired no round: the run began up to 25 deg off the target and the path law (bank 2 x error, 45 deg at
   most) had not turned it on when the break-off came; (b) the weapon on slot 23 was only ever dropped as a bomb, 16 EoD and 24 FH planes have rockets or
   cannons there: MiG-21 / MiG-17R rockets landed 24-86 m off, the MiG-17's 37 mm shells 94-112 m; (c) gun rounds pass about 1 m under the target.
   RULES [D]: mode 5 with stk = 1 flies its run with the NOSEAIM law on a led aim point (own speed, target speed, drop). Optional fields after sfo:
   mv (muzzle speed, mode 5), mg (its drop m/s2), ay (aim this much higher), av / ag (muzzle speed / drop of the slot 23 weapon, av = 0: none), agate (m at
   the target), arng (m), amode (1 = steer for that weapon, 0 = for the guns). Each weapon fires by its own lead and gate. */
/* v106m DOGAIM (s8t436; USER 2026-12-13: 'I went in a straight line a couple of times and the Mig's on my tail couldn't hit me'). FACTS [V replay
   20261212-233200 23:57-23:59, 150 shots of three MiGs at the player's Skyraider from 50-175 m]: the bullets follow the nose; the nose stood 0.7-2.6 deg off
   the led point for 2-3 s at a time (a steady error, not a swing) = 1.5-6 m at the target, the plane seen from behind is 1-2 m high. RULE (the optional
   'dog' field of the fly command): (1) the nose error is summed up (DOG_KI per s within DOG_I_DEG, at most DOG_I_MAX) and added to the error; (2) the led
   point has half the target's acceleration x time^2; (3) the aim point's apparent motion has both planes' accelerations; (4) the fine aim's bank also takes the
   error above / below the nose (in a 50 deg bank the elevator cannot move the nose sideways: 2.5 deg stayed); (5) the rudder is summed up too. [D, untested in a game] */
#define DOG_ACC_K 0.1f
#define DOG_KI 0.0f
#define DOG_I_DEG 8.0f
#define DOG_I_MAX 3.0f
#define DOG_LAG_S 0.06f
#define DOG_KB 2.5f
#define DOG_KV 0.6f
#define DOG_KY 0.7f
#define DOG_YD 4.0f
static void flyLead(FLY *f,const float *P,const float *T,const float *tv,float mv,float g,float *A){ float tf=0; for(int it=0;it<5;it++){
    float x=T[0]+(tv[0]-f->vx)*tf, y=T[1]+(tv[1]-f->vy)*tf+0.5f*g*tf*tf, z=T[2]+(tv[2]-f->vz)*tf; A[0]=x; A[1]=y; A[2]=z; x-=P[0]; y-=P[1]; z-=P[2]; tf=fsqrt(x*x+y*y+z*z)/mv; } }
static int flyGate(const float *P,const float *F,const float *A,float gate,float rng){ float d0=A[0]-P[0],d1=A[1]-P[1],d2=A[2]-P[2]; float n2=d0*d0+d1*d1+d2*d2, df=d0*F[0]+d1*F[1]+d2*F[2];
  if(df<=0.0f || n2>rng*rng) return 0; float s2=n2-df*df; return s2<=0.0f || s2*(n2+gate*gate)<gate*gate*n2; }   /* sin(off) < gate / sqrt(d2 + gate2) */
/* v106x HARDTURN (s8t490). FACTS [V soak 2026-12-21 04:36 FLY lines + replay_20261221-005934 at 10 Hz, FH Alpenfestung]: every Go-229 / Ar 234 was lost 22-27 s after boarding (8 of 8; the same in the
   user's round): the border turn after lift-off flew 75-80 deg of bank with 3/4 of the elevator: 18 deg/s, vertical lift 0.3 g, climb +14 -> -6 m/s in 3 s; then the ground guard of FLYTO (ground up to 3 s ahead along the
   velocity: a hill just outside the border) set bank 0 - straight on along the outside of the border until the pilot was dead (9-10 s out). Full elevator turns that jet at ~24 deg/s at 55 m/s (2.4 g): at 65 deg of bank it
   holds its height and turns 22 deg/s. RULE (mode 2 with stk = 2, sent by the brain for its border turns): full elevator, climb wanted at 15 deg, and the bank comes from what the plane can carry: f->hw = lift turn rate at
   full elevator scaled to 55 m/s, measured in flight; bank = acos((1 - ex) / n), ex > 0 while it climbs faster than HT_VY (steeper), < 0 while it sinks (flatter); under HT_H1 m of height the bank grows with the height from
   HT_H0 on; wings level only under HT_H0 m or 1 s before the ground; ground close ahead = 15 deg less than the level bank instead of none. Offline model of the three take-off lines: 5.6-19 s outside -> 0-2 s. Switch hardturn
   Second soak round (05:05, HT_K 18, ex >= -0.35): never outside (least 21 m inside), but at 85-90 m/s it held 75 deg and sank 4-6 m/s, 62 s of circling ended in a hill: HT_VY 2 -> 4, HT_K 5, ex >= -1.2 (sinking = up to 10 deg flatter) */
#define HT_VY 4.0f
#define HT_K 5.0f
#define HT_H0 8.0f
#define HT_H1 22.0f
#define HT_PULL 1.35f
#define HT_MIN_V 32.0f
static int g_hardTurn=1; static u32 g_hardTurnN;
/* v107g RUNHOLD (s8t502, USER BF1918 Amiens 2026-12-22: 'this plane could not take off. It would go in a circle at the end of the runway and then slam into
   an object and die'). FACTS [V replay 20261222-211725 + five server rounds: 28 of 38 Spad7_Rocket take-offs lost; Spad7_Rocket/Physics.con: main wheels 1 m apart,
   2 m ahead of the centre, rudder 1 m above it]: the start line is 10-14 deg off the parked nose; the run steered by rudder = 0.2 x error alone, full
   from 5 deg on. Under 12 m/s the rudder hardly turns the plane, at 13-17 m/s the held full rudder and the turn it makes lean it 13-18 deg OUT of the turn
   onto the outer wheel, that wheel drags the nose back and 45-100 deg past the line (ground loop); it never got over 18.7 m/s. RULE [D]: on the ground the rudder steers a TURN RATE (1.6 deg/s per deg of
   error, at most RUN_R_FREE; RUN_R_MAX once it leans out of the turn by RUN_LEAN1/2 - a plane that stands upright turns as sharply as before, the brain's curved take-offs (CURVELINE) count on 40-110 m) and gives way as soon as that rate is there; it gives way too while the plane leans away from the rudder's side (from
   RUN_LEAN0 deg on, RUN_LEANK of it left at RUN_LEAN1); the ailerons hold the wings level (over RUN_BANK0 deg, a known roll sign). Small errors steer as before (0.2 per deg). Switch runhold */
static int g_runHold=1; static u32 g_runHoldN;
#define RUN_R_FREE 25.0f
#define RUN_R_MAX 8.0f
#define RUN_LEAN0 3.0f
#define RUN_LEAN1 10.0f
#define RUN_LEANK 0.25f
#define RUN_BANK0 2.0f
static void runHold(float e,float r,float bank,float p,float *yc,float *rc){
  float ab=bank<0.0f?-bank:bank, rM=RUN_R_FREE, y, c;
  if(e*bank<0.0f) rM=RUN_R_MAX+(RUN_R_FREE-RUN_R_MAX)*fclamp((0.5f*RUN_LEAN1-ab)/RUN_LEAN0,0.0f,1.0f);
  y=fclamp((fclamp(1.6f*e,-rM,rM)-r)/8.0f,-1.0f,1.0f);
  if(y*bank<0.0f && ab>RUN_LEAN0) y*=fclamp((RUN_LEAN1-ab)/(RUN_LEAN1-RUN_LEAN0),RUN_LEANK,1.0f);   /* bank + = right wing down */
  *yc=y; c = ab>RUN_BANK0 ? -(bank>0.0f?bank-RUN_BANK0:bank+RUN_BANK0)/8.0f - p/60.0f : 0.0f; *rc=fclamp(c,-1.0f,1.0f); g_runHoldN++; }
static int hardTurn(FLY *f, float spd, float h, float y, float fla, float bank, float gam, float e, float *rc, float *pc){
  if(spd<HT_MIN_V || fabsf_(bank)>100.0f) return 0;
  float s55=spd/55.0f, gc=562.0f/spd, cb=fcosd(bank), sb=fabsf_(fsind(bank));
  if(!(f->hw>5.0f)) f->hw=18.0f;
  if(f->hpc>0.5f){ float w=(f->q+gc*cb*fcosd(gam))/s55/(0.22f+0.78f*f->hpc); f->hw+=0.02f*(fclamp(w,9.0f,36.0f)-f->hw); }
  float n=f->hw*s55*spd/562.0f; if(n<1.02f) n=1.02f;
  float ex=fclamp((f->vy-HT_VY)/HT_K,-1.2f,0.55f), c=fclamp((1.0f-ex)/n,0.05f,1.0f), bm=fatan2d(fsqrt(1.0f-c*c),c);
  float lo=fclamp((h-HT_H0)/(HT_H1-HT_H0),0.0f,1.0f)*90.0f; if(bm>lo) bm=lo;
  if(f->p3>10.0f && bm>f->p3) bm=f->p3;
  if(y+f->vy*1.5f<fla+6.0f){ float c1=1.0f/n, lv=fatan2d(fsqrt(1.0f-c1*c1),c1)-15.0f; if(lv<0.0f) lv=0.0f; if(bm>lv) bm=lv; }
  if(h<HT_H0 || (f->vy<0.0f && h-4.0f<-f->vy)) bm=0.0f;
  float bW=fclamp(e*2.0f,-bm,bm);
  float pull=fabsf_(e)>20.0f?HT_PULL:0.9f*fabsf_(e)/20.0f;
  *rc=fclamp((bW-bank)/30.0f-f->p/90.0f,-1.0f,1.0f);
  *pc=fclamp(fclamp((15.0f-gam)/8.0f,-1.0f,1.0f)*(cb>0.0f?cb:0.0f)+pull*sb-f->q/100.0f,-0.7f,1.0f);
  g_hardTurnN++; return 1; }
static void flyTick(void){
  static long long last; long long now; if(!g_flyQpf){ long long fq=0; QueryPerformanceFrequency(&fq); g_flyQpf=(u32)fq; if(!g_flyQpf) g_flyQpf=1; }
  QueryPerformanceCounter(&now); if((u32)(now-last) < g_flyQpf/125u) return; last=now; u32 tc=GetTickCount(); g_flyTicks++;
  int anyF=0; for(int s=0;s<FLYMAX;s++) if(g_fly[s].mode) anyF=1; if(!anyF) return;
  for(int s=0;s<FLYMAX;s++){ FLY *f=&g_fly[s]; if(!f->mode) continue; int k=f->k;
    if(k<0 || k>=g_nobj || (int)(f->until-tc)<=0){ flyStop(s,"expired"); continue; }
    u32 seat=seatOf(k); u32 root=seat?vehRoot(seat):0; float *m=(root && callable(root,0x3C))?((GetMat)(*(u32**)root)[15])((void*)root):0;
    if(!m || IsBadReadPtr(m,64)){ f->noPlane++; if(f->noPlane>250){ flyStop(s,"no plane"); } continue; } f->noPlane=0;
    float P[3]={m[12],m[13],m[14]}, F[3]={m[8],m[9],m[10]}, U[3]={m[4],m[5],m[6]}, R[3]={m[0],m[1],m[2]};
    float hn=fsqrt(F[0]*F[0]+F[2]*F[2]); float hr[3]={0,0,0}; if(hn>0.05f){ hr[0]=F[2]/hn; hr[2]=-F[0]/hn; }
    if(hn>0.3f && R[0]*hr[0]+R[2]*hr[2] < 0.0f){ R[0]=-R[0]; R[1]=-R[1]; R[2]=-R[2]; f->fl|=1; } else if(hn<=0.3f && (f->fl&1)){ R[0]=-R[0]; R[1]=-R[1]; R[2]=-R[2]; }
    float bank = hn>0.05f ? fatan2d(U[0]*hr[0]+U[2]*hr[2], U[1]) : f->bank;   /* + = right wing down (turns toward hr = heading rises) */
    float pit=fatan2d(F[1],hn), hd=fatan2d(F[0],F[2]);
    if(!f->have){ f->have=1; f->qt=now; f->px=P[0]; f->py=P[1]; f->pz=P[2]; f->f0x=F[0]; f->f0y=F[1]; f->f0z=F[2]; f->u0x=U[0]; f->u0y=U[1]; f->u0z=U[2]; f->r0x=R[0]; f->r0y=R[1]; f->r0z=R[2]; f->bank0=bank; f->hd0=hd; f->y0=P[1]; f->tc0=tc; f->tph=tc; }
    else { float dt=(float)(u32)(now-f->qt)/(float)g_flyQpf;
      if(dt>=0.025f && dt<1.0f){ float nvx=(P[0]-f->px)/dt, nvy=(P[1]-f->py)/dt, nvz=(P[2]-f->pz)/dt;
        { float o0=f->vx,o1=f->vy,o2=f->vz; f->vx=0.5f*f->vx+0.5f*nvx; f->vy=0.5f*f->vy+0.5f*nvy; f->vz=0.5f*f->vz+0.5f*nvz;
          f->oax+=DOG_ACC_K*((f->vx-o0)/dt-f->oax); f->oay+=DOG_ACC_K*((f->vy-o1)/dt-f->oay); f->oaz+=DOG_ACC_K*((f->vz-o2)/dt-f->oaz); }   /* v106m DOGAIM */
        float dF[3]={F[0]-f->f0x,F[1]-f->f0y,F[2]-f->f0z};
        float nq=(dF[0]*f->u0x+dF[1]*f->u0y+dF[2]*f->u0z)/dt*57.3f, nr=(dF[0]*f->r0x+dF[1]*f->r0y+dF[2]*f->r0z)/dt*57.3f, np_=fwrap(bank-f->bank0)/dt;
        { float p0_=f->p; f->q=0.5f*f->q+0.5f*nq; f->r=0.5f*f->r+0.5f*nr; f->p=0.5f*f->p+0.5f*np_;
          if(g_rollFit && f->mode>=2 && f->mode<=5 && f->spdN>18.0f && f->h>5.0f && fabsf_(bank)<RJ_BANK && fabsf_(f->q)<RJ_PULL && dt<0.12f) rjFeed(pcTpl(root),f->rcL,f->p,(f->p-p0_)/dt);   /* v107h ROLLFIT */
          if(g_rollTurn){ if(f->mode>=2 && f->mode<=5 && f->h>5.0f) rtFeed(f->rtS,pcTpl(root),fatan2d(f->vx,f->vz),bank,f->q,f->spdN,dt); else f->rtS[3]=0.0f; } }   /* v107h ROLLTURN */
        f->qt=now; f->px=P[0]; f->py=P[1]; f->pz=P[2]; f->f0x=F[0]; f->f0y=F[1]; f->f0z=F[2]; f->u0x=U[0]; f->u0y=U[1]; f->u0z=U[2]; f->r0x=R[0]; f->r0y=R[1]; f->r0z=R[2]; f->bank0=bank; }
      else if(dt>=1.0f){ f->qt=now; f->px=P[0]; f->py=P[1]; f->pz=P[2]; f->f0x=F[0]; f->f0y=F[1]; f->f0z=F[2]; f->bank0=bank; } }
    float spd=fsqrt(f->vx*f->vx+f->vy*f->vy+f->vz*f->vz), vh=fsqrt(f->vx*f->vx+f->vz*f->vz), gam=fatan2d(f->vy, vh>0.1f?vh:0.1f);
    float th=-1e9f; terrH(P[0],P[2],&th); float flo = th>f->floorY ? th : f->floorY; float h=P[1]-flo;
    /* v104l: ground AHEAD (1 / 2 / 3 s along the velocity) for the cruise floor and the ground guard - the floor was the ground under the
       plane only, and the patrol now flies at 45-90 m (USER 2026-11-15: fly low like the human fighters, median 37-52 m [V replay]) */
    float fla=flo; { int k_; for(k_=1;k_<=3;k_++){ float t2=-1e9f; terrH(P[0]+f->vx*(float)k_, P[2]+f->vz*(float)k_, &t2); if(t2>fla) fla=t2; } }
    f->h=h; f->bank=bank; f->pit=pit; f->gam=gam; f->spdN=spd; f->hd=hd;
    if(f->mode==6){ heliStep(f,k,tc,P,F,hn,fla); continue; }   /* v106f HELI */
    if(f->mode==7){ taxiStep(f,k,tc,P); continue; }   /* v106g TAXI */
    /* ---- target / aim point ---- */
    float A[3]={f->tx,f->ty,f->tz}; float pc=0, rc=0, yc=0, thr=1.0f; float gUp=25.0f, gDn=20.0f, bMax=60.0f; int aimFine=0; f->fire=0.0f;
    float G1[3]={0,0,0}, G2[3]={0,0,0}; int haveG=0; float dT=1e9f;   /* v106l: aim of the guns / of the slot 23 weapon */
    if((f->mode==3 || (f->mode==5 && f->stk==1)) && f->tgt){ float *tm=callable(f->tgt,0x3C)?((GetMat)(*(u32**)f->tgt)[15])((void*)f->tgt):0;
      if(tm && !IsBadReadPtr(tm,64)){ if(f->thave){ float dt2=(float)(u32)(now-f->tqt)/(float)g_flyQpf; if(dt2>=0.025f && dt2<1.0f){ float o0=f->tvx,o1=f->tvy,o2=f->tvz; f->tvx=0.6f*f->tvx+0.4f*(tm[12]-f->tpx)/dt2; f->tvy=0.6f*f->tvy+0.4f*(tm[13]-f->tpy)/dt2; f->tvz=0.6f*f->tvz+0.4f*(tm[14]-f->tpz)/dt2; f->tax+=DOG_ACC_K*((f->tvx-o0)/dt2-f->tax); f->tay+=DOG_ACC_K*((f->tvy-o1)/dt2-f->tay); f->taz+=DOG_ACC_K*((f->tvz-o2)/dt2-f->taz); f->tqt=now; f->tpx=tm[12]; f->tpy=tm[13]; f->tpz=tm[14]; } }
        else { f->thave=1; f->tqt=now; f->tpx=tm[12]; f->tpy=tm[13]; f->tpz=tm[14]; f->tvx=f->tvy=f->tvz=0; f->tax=f->tay=f->taz=0; f->iR=f->iV=f->iY=0; }
        /* v103zq: RELATIVE lead. FACT [V static]: FireArms addRootSpeed (template +0x3FC) defaults to 1 (ctor 0x53C589) and the launch code (0x53D52A)
           adds the root's velocity to the projectile -> plane bullets = own velocity + muzzle velocity: aim at T + (vT - vOwn) * tf, tf = |aim - P| / muzzle
           (offline sim: crossing 250 m 4.3 m -> 0 m miss; was tf = dist / (muzzle + own speed) with the target's absolute velocity) */
        if(f->mode==3){ float rvx=f->tvx-f->vx, rvy=f->tvy-f->vy, rvz=f->tvz-f->vz, mv=(f->p1>50?f->p1:400.0f);
        float tf=0; for(int it=0;it<4;it++){ float dx=f->tpx+rvx*tf-P[0], dy=f->tpy+rvy*tf-P[1], dz=f->tpz+rvz*tf-P[2]; tf=fsqrt(dx*dx+dy*dy+dz*dz)/mv; }
        A[0]=f->tpx+rvx*tf; A[1]=f->tpy+rvy*tf; A[2]=f->tpz+rvz*tf; } } else f->thave=0; }
    if(f->stk==1 && ((f->mode==3 && f->thave) || (f->mode==5 && f->phase==1))){   /* v106l: led aim points */
      float T[3]={f->tx,f->ty,f->tz}, tv[3]={0,0,0}; if(f->thave && f->tgt){ T[0]=f->tpx; T[1]=f->tpy+f->ay; T[2]=f->tpz; tv[0]=f->tvx; tv[1]=f->tvy; tv[2]=f->tvz; }
      float mv=f->mode==3 ? (f->p1>50?f->p1:400.0f) : (f->mv5>50?f->mv5:600.0f); flyLead(f,P,T,tv,mv,f->mg,G1); if(f->dog){ float tf=fsqrt((G1[0]-P[0])*(G1[0]-P[0])+(G1[1]-P[1])*(G1[1]-P[1])+(G1[2]-P[2])*(G1[2]-P[2]))/mv, k2=0.5f*tf*tf+DOG_LAG_S*tf; G1[0]+=fclamp(f->tax,-40.0f,40.0f)*k2; G1[1]+=fclamp(f->tay,-40.0f,40.0f)*k2; G1[2]+=fclamp(f->taz,-40.0f,40.0f)*k2; } haveG=1;   /* v106m DOGAIM (2) */
      if(f->av>0.0f){ flyLead(f,P,T,tv,f->av,f->ag,G2); haveG=2; } { float *W_=(haveG==2 && f->amode==1)?G2:G1; A[0]=W_[0]; A[1]=W_[1]; A[2]=W_[2]; }
      dT=fsqrt((T[0]-P[0])*(T[0]-P[0])+(T[1]-P[1])*(T[1]-P[1])+(T[2]-P[2])*(T[2]-P[2])); }
    if(haveG==2 && h>8.0f && flyGate(P,F,G2,f->agate>0.5f?f->agate:4.0f,f->arng>20.0f?f->arng:300.0f)){ f->bomb=1.0f; f->bombT=tc; f->altOn=1; f->fireN++; }
    else if(f->altOn && tc-f->bombT>100u){ f->altOn=0; f->bomb=0.0f; }
    float D[3]={A[0]-P[0],A[1]-P[1],A[2]-P[2]}; float dh=fsqrt(D[0]*D[0]+D[2]*D[2]), dist=fsqrt(dh*dh+D[1]*D[1]);
    float e=fwrap(fatan2d(D[0],D[2])-hd); float gD=fatan2d(D[1], dh>1?dh:1);
    /* ---- modes ---- */
    int ov[3]={0,0,0}; float ovv[3]={0,0,0};   /* raw slot overrides for the sign-test pulses: [0] slot 2 roll, [1] slot 1 pitch, [2] slot 0 yaw */
    if(f->mode==1){   /* TAKEOFF: straight run on the start heading, nose up at vrot, climb; sign tests */
      float vrot=f->p1>5?f->p1:27.0f, vtest=f->p2>5?f->p2:22.0f; int air=(P[1]>f->y0+3.0f) || (P[1]<f->y0-2.0f && spd>15.0f);
      thr=1.0f; yc = air ? 0.0f : fclamp(fwrap((f->p3>0.5f ? fatan2d(D[0],D[2]) : f->hd0)-hd)/5.0f,-1,1);   /* v103zp (USER s8t51: Japanese planes crashed into the island while the carrier turned): p3 = 1 -> steer at the brain's deck-line point (moves with the ship), else hold the start heading */ rc = air ? fclamp((0.0f-bank)/30.0f - f->p/90.0f,-1,1) : 0.0f;
      if(!air && g_runHold) runHold(fwrap((f->p3>0.5f ? fatan2d(D[0],D[2]) : f->hd0)-hd),f->r,bank,f->p,&yc,&rc);   /* v107g */
      if(f->phase==0){   /* on the deck / runway */
        if(air){ f->phase=1; f->tph=tc; f->tair=tc; f->cst=0; flyLog(f,"airborne"); }
        else if(f->sg[1]==0 && spd>=vtest && (f->cst!=0 || pit<6.0f) && f->tries<4){   /* v103zj: tail up first (pitch < 6 deg) */   /* pitch sign: raw +1 for 0.4 s, then -1 for 0.4 s; the one that raised the nose more = nose up */
          if(f->cst==0){ f->c0=pit; f->cst=1; f->tph=tc; } u32 el=tc-f->tph;
          if(f->cst==1){ ov[1]=1; ovv[1]=1.0f; if(el>=400){ f->c1=pit-f->c0; f->c0=pit; f->cst=2; f->tph=tc; } }
          else if(f->cst==2){ ov[1]=1; ovv[1]=-1.0f; if(el>=400){ float d2=pit-f->c0; f->cst=0; f->tries++; ov[1]=0;
              if(f->c1-d2>1.5f){ f->sg[1]=1; flyLog(f,"pitch sign +1 (deck test)"); } else if(d2-f->c1>1.5f){ f->sg[1]=-1; flyLog(f,"pitch sign -1 (deck test)"); } else flyLog(f,"pitch test unclear"); } } }
        else if(f->sg[1]!=0 && spd>=vrot) pc=fclamp((8.0f-pit)/8.0f,0.0f,1.0f) - f->q/60.0f; }   /* v103zk: rotate to ~8 deg nose up (was full up: s8t42 pitch 14-20 deg at liftoff, 25-56 deg after) */
      if(f->phase>=1){ float gWant = spd<vrot+6.0f ? 3.0f : 8.0f;   /* v103zk: speed first, then an 8 deg climb (Corsair climbs at pitch 5-7 deg, 55-60 m/s [V CAL]) */
        pc=fclamp((gWant-gam)/8.0f,-0.6f,1.0f) - f->q/60.0f;
        if(pit>15.0f){ float cap=-(pit-15.0f)/10.0f; if(pc>cap) pc=cap; }   /* nose-up cap 15 deg */
        if(spd<25.0f && h>10.0f){ float c2=fclamp((-3.0f-pit)/8.0f,-1.0f,0.0f); if(pc>c2) pc=c2; }   /* slow: nose to -3 deg for speed (s8t42 Zero 14 m/s at pitch 56) */
        if(P[1]<f->y0-1.0f && h<15.0f && spd>=25.0f) pc=fclamp((10.0f-pit)/8.0f,0.0f,1.0f);   /* sinking off the bow: level the nose, no full pull */
        if(f->sg[1]==0){   /* airborne, pitch sign still unknown: raw +1 for 0.25 s, the nose rate decides */
          if(f->cst!=10){ f->cst=10; f->tph=tc; } if(tc-f->tph<250){ ov[1]=1; ovv[1]=1.0f; }
          else { if(f->q>4.0f){ f->sg[1]=1; flyLog(f,"pitch sign +1 (air pulse)"); } else if(f->q<-4.0f){ f->sg[1]=-1; flyLog(f,"pitch sign -1 (air pulse)"); } else { flyLog(f,"pitch pulse unclear"); } f->cst=0; } }
        else if(h>=25.0f && f->sg[0]==0){   /* roll sign: raw +0.6 for 0.3 s */
          if(f->cst!=20){ f->cst=20; f->tph=tc; f->c0=bank; } if(tc-f->tph<300){ ov[0]=1; ovv[0]=0.6f; }
          else { float db=fwrap(bank-f->c0); f->cst=0; if(db>3.0f){ f->sg[0]=1; flyLog(f,"roll sign +1"); } else if(db<-3.0f){ f->sg[0]=-1; flyLog(f,"roll sign -1"); } else flyLog(f,"roll test unclear"); } }
        else if(f->sg[0]!=0 && h>=25.0f && f->sg[2]==0 && fabsf_(bank)<15.0f){   /* yaw sign: raw rudder +1 for 0.4 s, heading change decides */
          if(f->cst!=30){ f->cst=30; f->tph=tc; f->c0=hd; } if(tc-f->tph<400){ ov[2]=1; ovv[2]=1.0f; }
          else { float dy_=fwrap(hd-f->c0); f->cst=0; if(dy_>1.5f){ f->sg[2]=1; flyLog(f,"yaw sign +1"); } else if(dy_<-1.5f){ f->sg[2]=-1; flyLog(f,"yaw sign -1"); } else flyLog(f,"yaw test unclear"); } }
        if(f->phase==1 && f->sg[0]!=0 && f->sg[1]!=0 && h>=30.0f && (f->sg[2]!=0 || tc-f->tair>15000)){ f->phase=2; f->tph=tc; flyLog(f,"ready"); } } }
    else {
      if(f->mode==2){ float mh=f->p1>5?f->p1:60.0f; if(A[1]<fla+mh) A[1]=fla+mh; D[1]=A[1]-P[1]; gD=fatan2d(D[1], dh>1?dh:1); gUp=f->p2>1?f->p2:25.0f; gDn=20.0f; bMax=f->p3>10?f->p3:60.0f; }
      else if(f->mode==3){ gUp=40.0f; gDn=35.0f; bMax=75.0f; aimFine=1; float off=fatan2d(fsqrt(fclamp(1.0f-(D[0]*F[0]+D[1]*F[1]+D[2]*F[2])*(D[0]*F[0]+D[1]*F[1]+D[2]*F[2])/(dist*dist+1e-6f),0,1)), (D[0]*F[0]+D[1]*F[1]+D[2]*F[2])/(dist+1e-6f));
        if((haveG ? flyGate(P,F,G1,f->p3>0.3f?f->p3:5.0f,f->p2>10?f->p2:350.0f) : (off < fatan2d(f->p3>0.3f?f->p3:5.0f, dist>1.0f?dist:1.0f) && dist < (f->p2>10?f->p2:350.0f))) && h>15.0f){ f->fire=1.0f; f->fireN++; } }   /* v103zp (USER s8t51: US fighters a little inaccurate): p3 = gate in METRES at the target (was degrees) */
      /* v104l STRAFE = mode 5 (USER 2026-11-15 'implement them all': human fighters make their kills with the guns from a median 18 m
         height at 85 m range, 14 of 39 on infantry [V replay 2vbg7sjgfc]; the bots' planes fired 0 gun frames at ground targets). The dive's
         phases with a shallow angle: 0 approach at T.y + p3, 1 run in at T with the guns on while T is inside the gate (5 m at the target)
         and STRAFE_FIRE_M, no bomb, break off at p1 above T or STRAFE_BREAK_M short of it, 2 / 3 the v104h pull-out. Speed is held (no
         throttle cut). [D values] */
      else if(f->mode==4 || f->mode==5){   /* DIVE: 0 approach at T.y + p3, 1 dive at T, 2 pull out, 3 climb away */
        float rel=f->p1>5?f->p1:60.0f, dang=f->p2>5?f->p2:45.0f, ah=f->p3>20?f->p3:400.0f; float gyT=(f->gg>0 && f->tgy!=0)?f->tgy:f->ty, hT=P[1]-gyT;   /* v106a: over the REAL target (the aim is raised for the drop) */
        if(f->phase==0){ A[1]=gyT+ah; D[1]=A[1]-P[1]; gD=fatan2d(D[1],dh>1?dh:1); gUp=20.0f; gDn=15.0f; bMax=60.0f;
          float tg=fsind(dang)/fcosd(dang); float dst=hT/(tg>0.1f?tg:0.1f);
          if(f->mode==4 && f->gg>0){ float R_=spd/DIVE_PITCH_RAD, dr_=R_*(1.0f-fcosd(dang)); dst=R_*fsind(dang)+(hT>dr_?hT-dr_:0.0f)/(tg>0.1f?tg:0.1f); }   /* v105y CCIP (1) */
          int go5=1;   /* v106l: a run with stk = 1 starts lined up (STRAFE_LINE_DEG, 1.6 x inside 250 m) and not steeper than its slope + STRAFE_STEEP_DEG; no start inside STRAFE_EXT_M -> straight on, out to the run's length + STRAFE_OUT_M, and round again */
          if(f->mode==5 && f->stk==1){ float out5=dst+STRAFE_OUT_M; if(out5<STRAFE_OUT_M+300.0f) out5=STRAFE_OUT_M+300.0f; if(out5>900.0f) out5=900.0f;
            go5 = fabsf_(e)<(dh>250.0f?STRAFE_LINE_DEG:STRAFE_LINE_DEG*1.6f) && fatan2d(hT,dh>1.0f?dh:1.0f)<dang+STRAFE_STEEP_DEG && dh>STRAFE_EXT_M;
            if(!f->ext && dh<STRAFE_EXT_M){ f->ext=1; flyLog(f,"strafe: no line, out and round again"); } else if(f->ext && dh>out5) f->ext=0;
            f->lowR=0; if(g_lowRun && go5 && fabsf_(bank)>STRAFE_START_BANK) go5=0;   /* v106s LOWRUN (b) */
            if(g_lowRun && go5 && !f->ext && dh<=STRAFE_FIRE_M+30.0f && hT>rel+STRAFE_LOW_UP_M){   /* v106s LOWRUN (a) */
              float bo_=rel*dh/hT; if(bo_<STRAFE_BREAK_M) bo_=STRAFE_BREAK_M; if((dh<STRAFE_FIRE_M?dh:STRAFE_FIRE_M)-bo_>=STRAFE_LOW_RUN_M){ if(dst<dh+1.0f) dst=dh+1.0f; f->lowR=1; } }
            if(f->ext){ go5=0; A[0]=P[0]+F[0]*400.0f; A[2]=P[2]+F[2]*400.0f; dh=400.0f; e=0; gD=fatan2d(A[1]-P[1],400.0f); }
            D[0]=A[0]-P[0]; D[2]=A[2]-P[2]; dist=fsqrt(D[0]*D[0]+D[1]*D[1]+D[2]*D[2]); }
          if(go5 && dh < dst && (hT>rel+((f->mode==4 && f->gg>0)?10.0f:30.0f) || (f->mode==5 && f->lowR)) && fabsf_(e)<25.0f){ if(f->mode==5 && f->lowR && !(hT>rel+30.0f)){ g_lowRunN++; flyLog(f,"strafe low run"); }   /* v106b: a CCIP run starts 10 m over its release height (low shallow runs) */ f->phase=1; f->tph=tc; f->relN=0; f->dlT=0; f->dlP=0; f->dlH=0; f->dvV=spd; flyLog(f,"dive start"); } }
        if(f->phase==1 && f->mode==5){ gUp=10.0f; gDn=dang+10.0f; bMax=45.0f; aimFine=1;
          float df_=D[0]*F[0]+D[1]*F[1]+D[2]*F[2]; float off=fatan2d(fsqrt(fclamp(1.0f-df_*df_/(dist*dist+1e-6f),0,1)), df_/(dist+1e-6f));
          if(f->stk==1){ float ls_=(spd/0.7f)*(1.0f-fcosd(gam<0?-gam:0)); int ps_=0;
            if(g_pullSafe){ float lm_=pullLoss(f->vy,bank); if(lm_>ls_){ ls_=lm_; ps_=1; } }   /* v106t PULLSAFE (b) */
            float ha_=h; if(g_pullAhead){ ls_+=pitchLoss(f->vy,f->q); ha_=roomAhead(P,f->vx,f->vz,h,1); }   /* v106y PULLAHEAD */
            if(g_pullCurve){ ls_=pullCurve(spd,gam,f->vy,f->q,bank,pcK(pcTpl(root))); ps_=1; g_pullCurveN++; }   /* v107a PULLCURVE */
            float lo_=ls_+(gam<-25.0f?14.0f:8.0f), rl_=rel>lo_?rel:lo_; if(rel+ls_-8.0f>rl_) rl_=rel+ls_-8.0f;   /* v106l: own gate on the led aim; rel clears the things round the target, so a steep run breaks off higher by what the pull-out loses */
            if(haveG && flyGate(P,F,G1,5.0f,STRAFE_FIRE_M) && h>8.0f){ f->fire=1.0f; f->fireN++; }
            if(g_pullAhead && ha_<lo_ && !(hT<=rl_ || h<rl_*0.8f || dT<STRAFE_BREAK_M || df_<0.0f)){ f->phase=2; f->tph=tc; g_pullAheadN++; flyLog(f,"strafe break-off (ground ahead)"); }
            else if(hT<=rl_ || h<rl_*0.8f || dT<STRAFE_BREAK_M || df_<0.0f){ f->phase=2; f->tph=tc; if(ps_ && (hT<=rl_ || h<rl_*0.8f)){ g_pullSafeN++; flyLog(f,"strafe break-off (sink)"); } else flyLog(f,"strafe break-off"); } }
          else {
          if(off < fatan2d(5.0f, dist>1.0f?dist:1.0f) && dist<STRAFE_FIRE_M && h>8.0f){ f->fire=1.0f; f->fireN++; }
          if(hT<=rel || h<rel*0.8f || dist<STRAFE_BREAK_M || df_<0.0f){ f->phase=2; f->tph=tc; flyLog(f,"strafe break-off"); } } }
        if(f->phase==1 && f->mode==4){ gUp=10.0f; gDn=dang+10.0f; bMax=45.0f; aimFine=1; thr = spd>(f->spd>5?f->spd:70.0f) ? -1.0f : 0.0f; { if(f->dvV<5.0f && spd>5.0f) f->dvV=spd; /* taken up in this very tick: the speed was not known yet ([V w543 10:33:15]: engine off at 18 m/s) */ float vk_=f->dvV<DV_MIN?f->dvV:DV_MIN; if(g_divePower && thr==0.0f && spd<vk_+0.9f){ thr=fclamp((vk_-spd)/3.0f+0.3f,0.0f,1.0f); g_divePowerN++; } }   /* v107h DIVEPOWER */
          float qrad=0.7f; float rr=spd/qrad; float loss=rr*(1.0f-fcosd(gam<0?-gam:0)); { float sl_=pullLoss(f->vy,bank); if(g_pullSafe && sl_>loss){ loss=sl_; g_pullDiveN++; } }   /* v106x PULLSAFE (c) */ float ha_=h; if(g_pullAhead){ loss+=pitchLoss(f->vy,f->q); if(f->gg>0) ha_=roomAhead(P,f->vx,f->vz,h,2); }   /* v106y PULLAHEAD */ if(g_pullCurve){ loss=pullCurve(spd,gam,f->vy,f->q,bank,pcK(pcTpl(root))); g_pullCurveN++; }   /* v107a PULLCURVE */ float relH = rel>loss+(f->gg>0?12.0f:30.0f) ? rel : loss+(f->gg>0?12.0f:30.0f);   /* v106b: a CCIP run's late floor is loss + 12 (low shallow runs) */
          if(f->gg>0){   /* v105y CCIP (2) */
            float gy=f->tgy!=0?f->tgy:f->ty, hb=P[1]-gy; int n_=f->stk>0?(f->stk<6?f->stk:6):1, n0_=n_; if(f->sfo && f->sal>n_) n_=f->sal;   /* v106d SALVO (b) */
            float lv_=f->mv5>0.0f?f->mv5:0.0f, bx_=f->vx+F[0]*lv_, by_=f->vy+F[1]*lv_, bz_=f->vz+F[2]*lv_;   /* v107i RACKSPEED: rockets leave the rack along the nose */
            float tI=(by_+fsqrt(by_*by_+2.0f*f->gg*(hb>0?hb:0)))/f->gg, vh_=vh>1.0f?vh:1.0f, ux=f->vx/vh_, uz=f->vz/vh_;
            f->thrM=fsqrt(bx_*bx_+bz_*bz_)*tI; float ix=P[0]+bx_*tI-f->tx, iz=P[2]+bz_*tI-f->tz, al=ix*ux+iz*uz, cr=iz*ux-ix*uz, half=0.25f*(float)(n_-1)*vh*0.25f;   /* v106a: the impact point moves ~half the plane's ground speed per 0.25 s in a dive (offline sim: sticks 6 m apart) - stick centred */
            float arm_=dang*0.75f; if(g_lateBomb && arm_>DV_ARM_DEG) arm_=DV_ARM_DEG;   /* v107h LATEBOMB (2) */
            if(f->relN==0 && -gam>=arm_ && al<-half) f->relN=-1;   /* armed: in the dive with the impact point still short of the target */
            int dl_=g_dropLoad && lv_<=0.0f;   /* v107i: a rocket flies clear of its plane by itself */
            if(dl_) f->dlH=(f->relN>0 || f->dlT || (f->relN<0 && al>-half-DL_LEAD*spd));   /* v107h DROPLOAD */
            if(f->relN<=0){
              int go=(f->relN<0 && al>=-half && fabsf_(cr)<CCIP_CROSS_M && hb>10.0f);   /* v106b: was 20 */
              if(g_lateBomb && f->relN<0 && !f->dlT && al>half+DV_LATE_M && hb>10.0f){   /* v107h LATEBOMB: past the target the miss only grows: let go now if it is still near enough, else break off */
                g_lateBombN++; if(al*al+cr*cr<CCIP_ABORT_M*CCIP_ABORT_M) go=1; else { go=0; if(f->sal<=0){ f->phase=2; f->tph=tc; flyLog(f,"ccip abort (late)"); } } }
              if(go && dl_ && hb>=LOWPULL_M && hT>relH && h>=relH && dropLd(f->gg,U[1],spd,f->q)<DL_SEP){ if(!f->dlT){ f->dlT=tc?tc:1u; g_dropLoadN++; flyLog(f,"ccip wait (load)"); } if(tc-f->dlT<DL_WAIT) go=0; }   /* v107h */
              if(!go && f->phase==1 && (hT<=relH || h<relH || (g_pullAhead && ha_<loss+12.0f))){ if(fabsf_(al)<CCIP_ABORT_M && fabsf_(cr)<CCIP_ABORT_M) go=1; else if(f->sal>0){ go=2; if(f->sal>n_) n_=f->sal; } else { f->phase=2; f->tph=tc; flyLog(f,"ccip abort"); } }   /* v106d SALVO (a): drop them all instead of the abort */
              if(!go && g_divePower && f->phase==1 && f->relN<=0 && !f->dlT && tc-f->tph>DV_PASS_MS && fabsf_(e)>DV_PASS_DEG){ f->phase=2; f->tph=tc; flyLog(f,"ccip abort (passed)"); }   /* v107h DIVEPOWER: with the engine on it would circle there */
              if(go && dl_ && f->phase==1 && dropLd(f->gg,U[1],spd,f->q)<DL_SEP){ if(go==2 || n_>n0_) f->salN++; go=0; f->dlP=tc?tc:1u; f->dlN=n_; f->phase=2; f->tph=tc; g_dropLoadN++; flyLog(f,"ccip pull-up (load)"); }   /* v107h DROPLOAD (2): the floor or a low run cannot wait: pull up first, the bomb goes as soon as the plane carries load ([V w546 11:23:58]: let go at the floor while pushing 17 deg/s, burst 0.13 s later at its own plane; [V FH w549 12:03:33]: so did a Stuka's 'ccip salvo' at q -23, its crew died - the salvo waits too) */
              if(go){ f->bomb=1.0f; f->bombT=tc; f->bombN++; f->relN=n_; f->relMs=(u32)(n_-1)*250u+120u;
                if(go==2 || n_>n0_){ f->salN++; f->phase=2; f->tph=tc; flyLog(f,"ccip salvo"); }   /* v106d: the whole load falls along the pull-up */
                else if(g_pullAhead && hb>=LOWPULL_M && ha_<loss+5.0f+(f->vy<0.0f?-f->vy:0.0f)*0.001f*(float)f->relMs){ f->phase=2; f->tph=tc; g_pullAheadN++; flyLog(f,"ccip release pull-up (ground ahead)"); }   /* v106y (c) */
                else if(hb<LOWPULL_M){ f->phase=2; f->tph=tc; flyLog(f,"ccip release pull-up"); } else flyLog(f,"ccip release"); } }
            else if(tc-f->bombT>=f->relMs || (g_pullAhead?ha_:h)<loss+15.0f){ f->bomb=0.0f; f->phase=2; f->tph=tc; flyLog(f,"stick done"); } }
          else if(hT<=relH || h<relH){ f->bomb=1.0f; f->bombT=tc; f->bombN++; f->phase=2; f->tph=tc; flyLog(f,"bomb release"); } }
        if(f->phase==2){ A[0]=P[0]+F[0]*200.0f; A[1]=P[1]+200.0f; A[2]=P[2]+F[2]*200.0f; gUp=20.0f; gDn=0.0f; bMax=10.0f; e=0;
          if(f->pcT!=f->tph){ f->pcT=f->tph; f->pcTp=pcTpl(root); f->pcY=f->pcLo=P[1]; f->pcV=spd; f->pcG=gam; f->pcVy=f->vy; f->pcQ=f->q; f->pcB=bank; } else if(P[1]<f->pcLo) f->pcLo=P[1];   /* v107a */
          if(f->dlP && (dropLd(f->gg,U[1],spd,f->q)>=DL_SEP || tc-f->dlP>=DL_WAIT)){ f->dlP=0; f->bomb=1.0f; f->bombT=tc; f->bombN++; f->relN=f->dlN; f->relMs=(u32)(f->dlN-1)*250u+120u; flyLog(f,"ccip release (load)"); }   /* v107h DROPLOAD (2) */
          if(gam>3.0f || tc-f->tph>4000){ pcEnd(f,gam>0.0f?0.0f:gam); f->phase=3; f->tph=tc; flyLog(f,"pulled out"); } }   /* v104h: was gam > 5 under full elevator */
        if(f->phase==3){ A[0]=P[0]+F[0]*300.0f; A[1]=gyT+ah; A[2]=P[2]+F[2]*300.0f; e=0; gUp=10.0f; bMax=30.0f; }
        if(f->bomb>0 && tc-f->bombT>(f->relN>0 && f->gg>0 ? f->relMs : 350u)) f->bomb=0.0f;   /* v105y: a CCIP stick holds the button for its bombs */
        if(f->phase>=2){ dh=fsqrt((A[0]-P[0])*(A[0]-P[0])+(A[2]-P[2])*(A[2]-P[2])); gD=fatan2d(A[1]-P[1],dh>1?dh:1); } }
      /* guidance -> wanted bank + flight-path angle */
      float sx_=0.0f; if(g_slipAim && aimFine && f->mode==4 && spd>10.0f && fabsf_(e)<60.0f){ float sl_=fwrap(fatan2d(f->vx,f->vz)-hd); if(sl_>90.0f || sl_<-90.0f) sl_=0.0f; sx_=sl_>SLIP_DEG?sl_-SLIP_DEG:(sl_<-SLIP_DEG?sl_+SLIP_DEG:0.0f); if(sx_!=0.0f) g_slipAimN++; }   /* v107h SLIPAIM */
      float eS_=e-sx_;   /* the flight path off the target (the slip beyond SLIP_DEG), not the nose: the bomb goes where the path goes */
      float kp_=90.0f, kb_=2.0f, eL_=eS_; if(g_rollFit){ float J_=rjJ(pcTpl(root)); kp_=J_<45.0f ? fclamp(35.0f*J_/45.0f,12.0f,35.0f) : fclamp(35.0f+(J_-45.0f)*1.22f,35.0f,90.0f);   /* v107h ROLLFIT */
        if(aimFine && f->mode==4) kb_=fclamp((g_slipAim?0.7f:0.5f)*fsqrt(J_/30.0f)*spd/14.4f,0.3f,2.0f);
        if(fabsf_(e)<60.0f) eL_=eS_-0.5f*fclamp((RJ_J0-J_)/45.0f,0.0f,1.0f)*(f->q*fsind(bank)+f->r*fcosd(bank))/(hn>0.3f?hn:0.3f);
        if(g_rollTurn && aimFine && f->mode==4 && fabsf_(e)<60.0f){ float rt_=RT_SHARE*rtK(pcTpl(root))*bank; eL_+=rt_; if(rt_>1.0f || rt_<-1.0f) g_rollTurnN++; } }   /* v107h ROLLTURN: what rolling level will still turn the path */
      float rk_=1.0f/30.0f, rd_=1.0f/kp_; if(g_quickRoll && g_rollFit && g_rollTurn && aimFine && f->mode==4 && f->phase==1 && spd>15.0f && fabsf_(e)<60.0f && rtK(pcTpl(root))<RT_RUD){   /* v107i QUICKROLL */
        quickRoll(rjJ(pcTpl(root)),spd,eS_,(f->q*fsind(bank)+f->r*fcosd(bank))/(hn>0.3f?hn:0.3f),bank,&eL_,&kb_,&rk_,&rd_); g_quickRollN++; }
      float gW=fclamp(gD,-gDn,gUp); float bW=fclamp(eL_*kb_,-bMax,bMax);
      if(g_leadBank && g_rollFit && aimFine && f->mode==4 && f->phase==1 && f->gg>0 && fabsf_(e)<60.0f){ float lb_=leadBank(rjJ(pcTpl(root)),spd,eL_,dh,f->thrM); if(lb_>fabsf_(bW)){ bW=eL_>0.0f?lb_:-lb_; g_leadBankN++; } }   /* v107j LEADBANK */
      if(fabsf_(e)>120.0f) bW = e>0?bMax:-bMax;
      if(spd<28.0f && h>25.0f && !((f->mode==4 || f->mode==5) && f->phase==1)){ if(gW>-5.0f) gW=-5.0f; bW=fclamp(bW,-30,30); }   /* v103zk: 22 -> 28 m/s, any mode but the dive itself */   /* slow: nose down for speed (zoom stall 7-13 m/s [V CAL]) */
      if(h<20.0f || P[1]+f->vy*2.5f < fla+10.0f){ if(!((f->mode==4 || f->mode==5) && f->phase==1 && h>f->p1*0.5f)){ bW=0.0f; gW=15.0f; } }   /* ground / water guard */
      rc=fclamp((bW-bank)*rk_ - f->p*rd_,-1,1);
      float cb=fcosd(bank), sb=fsind(bank); float pull = fabsf_(e)>5.0f ? 0.9f : 0.9f*fabsf_(e)/5.0f;
      float gv_=fclamp((gW-gam)/8.0f,-1,1); if(f->dlH && f->mode==4 && f->phase==1 && gv_<0.0f) gv_=0.0f;   /* v107h DROPLOAD */
      pc = gv_*(cb>0?cb:0) + pull*fabsf_(sb) - f->q/100.0f;
      if(fabsf_(bank)>100.0f) pc=0.0f; pc=fclamp(pc,-0.7f,1.0f);
      if(pit>30.0f && spd<45.0f){ float cap=-(pit-30.0f)/10.0f; if(pc>cap) pc=cap; }   /* v103zk: no nose-high climb at low speed */
      /* v104h PULL-OUT BY NOSE ATTITUDE AND PITCH RATE (USER Market Garden tests 8 + 9: 'planes pitch up too aggressively after dropping a
         bomb, leading to stalling'; 'still pitched up and put themselves into a stall'). FACTS [V FLY traces, 14 of 14 releases]: phase 2 held
         FULL elevator until the flight PATH was 5 deg up - nose -43 -> +16 deg in 1.0-1.2 s, still turning 60-90 deg/s; the law below
         ((gW-gam)/8 - q/100) steers the path only, so it kept pulling / pushed too little and the nose went on to +59..+82 deg, 8-16 m/s.
         A push of -0.4..-0.7 did not stop that rate inside a second [V test 9: FLYTO with gW 8 was in control 0.1-0.3 s after 'pulled out'].
         NOW [D, untested in a game]: phases 2 and 3 command a PITCH RATE toward a nose attitude - phase 2: nose to +8 deg at 60 deg/s at
         most (the release height assumes 40: qrad above), easing off from 24 deg below it, until the path is 3 deg up (or 4 s); phase 3:
         nose held at +10 deg until the brain's next command. Path still down and the ground under 25 m or reached within 1 s at this
         sink rate: nose to +20 deg at up to 75 deg/s. Values from a rough model fitted to the traces (ev/t9/dllsim2.py): nose peak
         +9..+21 deg, low point 20-35 m after a release at 80 m (the model loses about twice the height the traces show). */
      if((f->mode==4 || f->mode==5) && f->phase>=2){ float pT = f->phase==2 ? 8.0f : 10.0f; float qW=fclamp((pT-pit)*2.5f,-20.0f,60.0f);
        if(gam<0.0f && (h<25.0f || P[1]+f->vy*1.0f < flo+12.0f)) qW=fclamp((20.0f-pit)*4.0f,-20.0f,75.0f);
        if(g_pullSafe && f->phase==2 && fabsf_(bank)>90.0f && qW>0.0f){ qW=0.0f; g_pullInvN++; }   /* v106t PULLSAFE (b): roll upright first */
        pc=fclamp((qW-f->q)/25.0f,-1.0f,1.0f); if(f->phase==2) rc=fclamp((0.0f-bank)/30.0f,-1,1); }
      /* v104h NOSE GUARD for FLYTO (the same blindness in level flight / climbs): wings near level, the nose more than 15 deg above the
         flight path and more than 10 deg above the wanted path -> the command may not exceed what opposes the pitch rate */
      if(f->mode==2 && fabsf_(bank)<30.0f && pit-gam>15.0f && pit>gW+10.0f){ float cap=-f->q/40.0f-(pit-gam-15.0f)/20.0f; if(pc>cap){ pc=cap<-1.0f?-1.0f:cap; f->noseG++; } }
      if(f->mode==2 && f->stk==2 && g_hardTurn) hardTurn(f,spd,h,P[1],fla,bank,gam,e,&rc,&pc);   /* v106x */
      f->hpc = f->mode==2 ? pc : 0.0f;
      /* v106k NOSEAIM (s8t429; USER 2026-12-12: 'Planes don't seem able to shoot enemy helicopters. They miss nearly every shot'). FACTS [V replay
         20261212-112636 + FLY lines]: the planes' bursts at helicopters were 0.1-0.6 s long (25 s of fire all round), median miss ~10 m; the law above steers
         the flight PATH onto the aim point (the nose stands 3500 / v^2 deg per g above it: 3-5 deg at 35-45 m/s = 10-17 m at 200 m), and with the nose
         20-25 deg off, the bank (2 x error) and the path term cancel - the nose never comes on (game: bank 60-75, climbing 5-10 deg). NOW (mode 3 with
         stk = 1): the NOSE is steered, with the aim point's apparent motion added: (a) pull turn - bank = the direction of the wanted nose rate plus
         gravity, past 90 deg when the nose is above the target, pull = the rate; (b) push - the target well below the nose: wings near level, push;
         (c) fine aim within 8 deg - small bank, rudder, pitch on the nose error. Offline model (aoa + turn rates fitted to the FLY lines): hits a minute
         on a helicopter 0.2 -> 150-190, on a turning plane 6 -> 220. [D, untested in a game] */
      if((f->mode==3 || (f->mode==5 && f->phase<=1)) && f->stk==1 && dist>1.0f && spd>=28.0f && fabsf_(bank)<135.0f){
        float df=D[0]*F[0]+D[1]*F[1]+D[2]*F[2], d2=dist*dist-df*df; float off=fatan2d(fsqrt(d2>0.0f?d2:0.0f),df);
        int low = (f->mode==5 && f->phase==1) ? 0 : off<20.0f ? (h<12.0f || P[1]+f->vy*1.5f<fla+8.0f) : (h<20.0f || P[1]+f->vy*2.5f<fla+10.0f);
        if(!low){ float hu[3]={F[1]*hr[2], F[2]*hr[0]-F[0]*hr[2], -F[1]*hr[0]}; float df1=df>1.0f?df:1.0f;
          float rv[3]={(f->thave?f->tvx:0.0f)-f->vx,(f->thave?f->tvy:0.0f)-f->vy,(f->thave?f->tvz:0.0f)-f->vz};
          float eR,eV,lR=0.0f,lV=0.0f; if(f->dog && f->thave){ float tf=dist/(f->mode==3 ? (f->p1>50?f->p1:400.0f) : (f->mv5>50?f->mv5:600.0f)); rv[0]+=fclamp(f->tax-f->oax,-40.0f,40.0f)*tf; rv[1]+=fclamp(f->tay-f->oay,-40.0f,40.0f)*tf; rv[2]+=fclamp(f->taz-f->oaz,-40.0f,40.0f)*tf; }   /* v106m DOGAIM (3) */
          if(off<60.0f){ eR=fatan2d(D[0]*hr[0]+D[2]*hr[2],df1); eV=fatan2d(D[0]*hu[0]+D[1]*hu[1]+D[2]*hu[2],df1);
            lR=(rv[0]*hr[0]+rv[2]*hr[2])/dist*57.3f; lV=(rv[0]*hu[0]+rv[1]*hu[1]+rv[2]*hu[2])/dist*57.3f; }
          else { eR=e; eV=fclamp(gD,-15.0f,15.0f)-pit; }
          if(f->dog){ float di=f->iqt ? (float)(u32)(now-f->iqt)/(float)g_flyQpf : 0.0f; f->iqt=now; if(di>0.2f) di=0.0f;   /* v106m DOGAIM (1) */
            if(off<DOG_I_DEG){ f->iR=fclamp(f->iR+DOG_KI*eR*di,-DOG_I_MAX,DOG_I_MAX); f->iV=fclamp(f->iV+DOG_KI*eV*di,-DOG_I_MAX,DOG_I_MAX); } else { f->iR-=f->iR*fclamp(2.0f*di,0.0f,1.0f); f->iV-=f->iV*fclamp(2.0f*di,0.0f,1.0f); }
            if(off<20.0f){ eR+=f->iR; eV+=f->iV; } }
          float wm = spd>45.0f ? 40.0f : 40.0f*fclamp((spd-25.0f)/20.0f,0.35f,1.0f); float gc=562.0f/spd;   /* the rate gravity turns the path at (9.81 / v, deg/s) */
          float wR=fclamp(3.0f*eR+lR,-wm,wm), wU=fclamp(3.0f*eV+lV,-25.0f,wm*0.6f); float bT,qW;
          if(f->push) f->push=!(eV>-2.0f || fabsf_(eR)>-1.2f*eV); else f->push=(eV<-6.0f && fabsf_(eR)<-0.5f*eV);
          if(f->push){ bT=fclamp(eR,-25.0f,25.0f); qW=wU*cb; }
          else if(off>8.0f){ bT=fabsf_(wR)>1.0f ? fclamp(fatan2d(wR,wU+gc),-110.0f,110.0f) : 0.0f; qW=wR*sb+wU*cb; if(qW<0.0f) qW=0.0f; }
          else if(f->dog){ float vu=gc+DOG_KV*eV+lV; bT=fclamp(fatan2d(DOG_KB*eR+lR,vu>2.0f?vu:2.0f),-85.0f,85.0f); qW=wR*sb+wU*cb; }   /* v106m DOGAIM (4) */
          else { bT=fclamp(fatan2d(1.8f*eR+lR,gc),-60.0f,60.0f); qW=wR*sb+wU*cb; }
          int lb_=0; if(g_lowBank){ float hl_=P[1]-fla<h?P[1]-fla:h; if(hl_<LOWBANK_H){ float cap_=(f->mode==5 && f->phase==1)?LOWBANK_RUN_DEG:LOWBANK_DEG;   /* v106t LOWBANK (a) */
              lb_=1; if(bT>cap_ || bT<-cap_){ bT=bT>0.0f?cap_:-cap_; g_lowBankN++; if(tc-f->lbT>3000){ f->lbT=tc; flyLog(f,"lowbank: bank capped near the ground"); } } } }
          rc=fclamp((bT-bank)/25.0f-f->p/90.0f,-1.0f,1.0f); qW=fclamp(qW,-25.0f,40.0f); if(fabsf_(fwrap(bT-bank))>50.0f) qW*=0.4f;   /* roll first */
          if(lb_ && fabsf_(bank)>90.0f && qW>0.0f){ qW=0.0f; g_lowBankInvN++; }   /* v106t LOWBANK (a): no pull upside down near the ground */
          pc=fclamp((qW-f->q)/25.0f+qW/60.0f,-1.0f,1.0f);
          if(pit>35.0f && spd<45.0f && pc>0.0f) pc=0.0f;   /* no stall in a zoom */
          aimFine = (fabsf_(bank)<25.0f || off<8.0f); } }
      if(aimFine && (fabsf_(bank)<25.0f || f->stk==1)){ float dr=D[0]*R[0]+D[1]*R[1]+D[2]*R[2], df=D[0]*F[0]+D[1]*F[1]+D[2]*F[2]; yc=fclamp((fatan2d(dr,df)+2.0f*sx_)/6.0f,-1,1);   /* v107h SLIPAIM: no rudder that only turns the nose */
        if(f->mode==4 && f->phase==1 && spd>10.0f && (g_slipAim==2 || (g_slipAim==3 && (f->k&1)) || (g_slipAim==1 && g_rollTurn && rtK(pcTpl(root))<RT_RUD))) yc=fclamp(fwrap(fatan2d(f->vx,f->vz)-hd)/SLIP_YK,-1,1);   /* the nose follows the path: for planes whose path swings away when they roll (Caudron; rudder on the target pushed its path 12 deg the other way in 2 s [V w545]). The others aim better with the rudder on the target (Breguet 0-3 m beside in w545, 5-10 m in w546-w547) */
        if(f->dog && haveG && f->thave){ float er_=fatan2d(dr,df>1.0f?df:1.0f), dy_=f->yqt ? (float)(u32)(now-f->yqt)/(float)g_flyQpf : 0.0f; f->yqt=now; if(dy_>0.2f) dy_=0.0f;   /* v106m DOGAIM (5) */
          if(fabsf_(er_)<DOG_I_DEG) f->iY=fclamp(f->iY+DOG_KY*er_*dy_,-DOG_I_MAX,DOG_I_MAX); else f->iY=0.0f; yc=fclamp((er_+f->iY)/DOG_YD,-1,1); } }
      if(f->mode!=4 || f->phase!=1){ float vt=f->spd>5?f->spd:55.0f; thr = spd<vt-3.0f ? 1.0f : (spd>vt+6.0f ? -1.0f : 0.0f); }
      if(f->sg[0]==0 || f->sg[1]==0) f->note[0]='!'; }
    /* v103zk: the v103zj online sign flip is REMOVED (s8t42 FACT: 7 flips, all wrong - after liftoff the nose kept rising from the rotation while
       the controller pushed (pc < -0.6, q > 6), and near the stall (27 m/s, bank -49) the nose dropped while it pulled; every deck test said
       pitch -1 (AichiVal, SBD, Zero, Corsair; s8t41 raw +1 = nose down agrees) -> the deck test is the source, learned_calib keeps it). */
    /* ---- outputs: signed commands, or the raw test pulse ---- */
    f->out[2] = ov[0] ? ovv[0] : (f->sg[0]!=0 ? rc*f->sg[0] : 0.0f); f->rcL = (!ov[0] && f->sg[0]!=0) ? rc : 0.0f; f->ycL=yc;   /* v107h */
    f->out[1] = ov[1] ? ovv[1] : (f->sg[1]!=0 ? pc*f->sg[1] : 0.0f);
    f->out[0] = ov[2] ? ovv[2] : (f->sg[2]!=0 ? yc*f->sg[2] : 0.0f);
    f->thr=thr; flyOut(k,f);
    if(tc-f->lastLog>((g_diveLog && f->mode==4 && f->phase==1)?200u:2000u)){ f->lastLog=tc; flyLog(f,"tick"); } } }
static void flyCmd(const char *c){ const char *p=c+4; int bi=(int)parseF(&p); int mode=(int)parseF(&p); int ms=(int)parseF(&p); pktBegin();
  if(bi<0||bi>=g_nobj||!g_isAI[bi]){ puts_("fly err bad bot"); pktEnd(); return; }
  if(mode<=0){ int s=flySlot(bi,0); if(s>=0) flyStop(s,"off (brain)"); puts_("fly off "); int_(bi); pktEnd(); return; }
  int s=flySlot(bi,1); if(s<0){ puts_("fly err full"); pktEnd(); return; } FLY *f=&g_fly[s];
  float tx=parseF(&p), ty=parseF(&p), tz=parseF(&p), sp=parseF(&p), a1=parseF(&p), a2=parseF(&p), a3=parseF(&p); u32 tg=parseHex(&p);
  float sr=parseF(&p), spp=parseF(&p), sy=parseF(&p), flo=parseF(&p);
  float tgy=parseF(&p), gg=parseF(&p); int stk=(int)parseF(&p); f->tgy=tgy; f->gg=gg; f->stk=stk;
  { int sal=(int)parseF(&p), sfo=(int)parseF(&p); f->sal=sal<0?0:(sal>20?20:sal); f->sfo=sfo>0; }
  f->mv5=parseF(&p); f->mg=parseF(&p); f->ay=parseF(&p); f->av=parseF(&p); f->ag=parseF(&p); f->agate=parseF(&p); f->arng=parseF(&p); f->amode=(int)parseF(&p); f->dog=(int)parseF(&p); f->rk=(int)parseF(&p);   /* v106l: optional (0 = as before); v106m dog */   /* v106d SALVO: bombs left (0 = abort as before), 1 = drop them all at the release */   /* v105y CCIP: optional (0 = the old release) */
  if(f->mode!=mode){ f->phase=0; f->cst=0; f->push=0; f->hw=0.0f; f->hpc=0.0f; f->tries=0; f->thave=0; f->altOn=0; f->ext=0; f->lowR=0; if(!(f->bomb>0 && f->relN>0 && GetTickCount()-f->bombT<f->relMs)) f->bomb=0;   /* v106d: a salvo keeps falling through the egress */ if(f->mode && mode==1) f->have=0; }
  f->mode=mode; if(ms>15000) ms=15000; f->until=GetTickCount()+(u32)(ms>0?ms:1000); f->tx=tx; f->ty=ty; f->tz=tz; f->spd=sp; f->p1=a1; f->p2=a2; f->p3=a3;
  if(f->tgt!=tg) f->thave=0; f->tgt=tg; f->floorY=flo;
  if(sr!=0) f->sg[0]=sr>0?1.0f:-1.0f; if(spp!=0) f->sg[1]=spp>0?1.0f:-1.0f; if(sy!=0) f->sg[2]=sy>0?1.0f:-1.0f;   /* 0 = keep what this flight learned */
  puts_("fly ok "); int_(bi); puts_(" m"); int_(mode); pktEnd(); }
static void flyRep(const char *c){ const char *p=c+7; int bi=(int)parseF(&p); pktBegin(); int s=(bi>=0&&bi<g_nobj)?flySlot(bi,0):-1;
  puts_("flyrep "); int_(bi); if(s<0){ puts_(" off"); pktEnd(); return; } FLY *f=&g_fly[s];
  puts_(" m "); int_(f->mode); puts_(" ph "); int_(f->phase); puts_(" pos "); flt_(f->px); puts_(" "); flt_(f->py); puts_(" "); flt_(f->pz);
  puts_(" v "); flt_(f->vx); puts_(" "); flt_(f->vy); puts_(" "); flt_(f->vz); puts_(" spd "); flt_(f->spdN); puts_(" h "); flt_(f->h); puts_(" bank "); flt_(f->bank); puts_(" pitch "); flt_(f->pit);
  puts_(" gam "); flt_(f->gam); puts_(" hd "); flt_(f->hd); puts_(" signs "); int_((int)f->sg[0]); puts_(" "); int_((int)f->sg[1]); puts_(" "); int_((int)f->sg[2]);
  puts_(" out "); flt_(f->out[0]); puts_(" "); flt_(f->out[1]); puts_(" "); flt_(f->out[2]); puts_(" "); flt_(f->thr);
  puts_(" fire "); int_((int)f->fireN); puts_(" bombs "); int_((int)f->bombN+((f->mode==4 && f->dlP)?1:0));   /* v107h: the bomb that waits for the pull-up is on its way (else the brain takes phase 2 for an abort) */ puts_(" salvo "); int_((int)f->salN); puts_(" noplane "); int_((int)f->noPlane); puts_(" ticks "); int_((int)g_flyTicks); if(g_hardTurn){ puts_(" hard "); int_((int)g_hardTurnN); } if(g_runHold){ puts_(" run "); int_((int)g_runHoldN); }
  if(g_pullCurve){ u32 st_=(f->k>=0 && f->k<g_nobj)?seatOf(f->k):0; puts_(" lk "); int_((int)(pcK(pcTpl(st_?vehRoot(st_):0))*10000.0f+0.5f)); }
  if(f->rk && f->k>=0 && f->k<256){ puts_(" rk "); int_((int)(g_rkS[f->k]*10.0f)); } pktEnd(); }   /* v107a: the lift the pull-out height reckons with, x 10000; v107b: seconds of rocket thrust x 10 */

static u32 g_lastPlayerLog;
static void poll(void){
  if(g_scanDone && !g_soldierVt){ g_scanDone=0; puts_("F7: soldier type not known yet - wait until a bot walks on foot (F8 spins a soldier when it is)"); flush_(); }
  if(g_scanDone){ g_scanDone=0; int nh=0; u32 cand=0; puts_("SCAN soldiers found="); int_(g_nfound); flush_();
    for(int i=0;i<g_nfound;i++){ int ai=isAISoldier(g_found[i]); if(!ai) nh++; } (void)cand;
    g_player=0; puts_("  bots="); int_(g_nfound-nh); puts_(" others="); int_(nh); puts_(" - now WALK for 10 s"); flush_(); }
  if(g_moveReport){ g_moveReport=0; int best=-1, nm=0; puts_("MOVEMENT over 10 s (non-bot objects that moved > 2 units):"); flush_();
    for(int i=0;i<g_nbase;i++){ if(isAISoldier(g_baseAddr[i]) || g_moved[i]<4.0f) continue; nm++;
      puts_("  moved "); hex_(g_baseAddr[i]); puts_(" dist^2="); flt_(g_moved[i]); flush_(); if(best<0 || g_moved[i]>g_moved[best]) best=i; }
    if(best>=0 && g_moved[best]>25.0f){ g_player=g_baseAddr[best]; g_autoFind=0; puts_("PLAYER (moved most) = "); hex_(g_player); puts_(" of "); int_(nm); puts_(" movers"); flush_(); }
    else { puts_(g_autoFind?"auto player search: nobody moved > 5 units yet, retrying":"no non-bot object moved enough"); flush_(); } }
  { static u32 lastT; u32 t3=GetTickCount(); if(t3-lastT>3000){ lastT=t3;
      puts_("PERCEPTION queries="); int_((int)g_cTot); puts_(" targets="); int_(g_nt); flush_(); g_cTot=0;
      for(int t=0;t<g_nt;t++){ if(!g_tV[t] && !g_tL[t]) continue; float *m=targetMat(g_tObj[t]);
        puts_("  tgt="); hex_(g_tObj[t]); puts_(" vt="); hex_(g_tVt[t]); puts_(" vis "); int_((int)g_tVT[t]); puts_("/"); int_((int)g_tV[t]);
        puts_(" lof "); int_((int)g_tLT[t]); puts_("/"); int_((int)g_tL[t]);
        if(m){ puts_(" pos="); flt_(m[12]); puts_(","); flt_(m[14]); } flush_(); g_tV[t]=g_tVT[t]=g_tL[t]=g_tLT[t]=0; } } }
  if(g_player){ static u32 lastP; u32 t2=GetTickCount(); if(t2-lastP>2000){ lastP=t2;
      for(int k=0;k<g_npb;k++){ if(!g_pv[k] && !g_pl[k]) continue; puts_("  SEES-PLAYER bot="); hex_(g_pb[k]); puts_(" vt="); hex_(g_pbVt[k]);
        puts_(" visible "); int_((int)g_pvT[k]); puts_("/"); int_((int)g_pv[k]); puts_(" lineOfFire "); int_((int)g_plT[k]); puts_("/"); int_((int)g_pl[k]);
        puts_(" otherQueries="); int_((int)g_other[k]); flush_(); g_pv[k]=g_pvT[k]=g_pl[k]=g_plT[k]=g_other[k]=0; } } }
  if(g_player){ u32 t=GetTickCount(); if(t-g_lastPlayerLog>1000){ g_lastPlayerLog=t;
      if(!soldierMat(g_player)){ puts_("PLAYER object gone - will re-detect when you move after respawning"); flush_(); g_player=0; g_playerHandle=0; g_autoFind=1; } else logMat("PLAYER ",g_player); } }
    netTick(); /* v42 */
    { long long fa,fb; QueryPerformanceCounter(&fa); flyTick(); QueryPerformanceCounter(&fb); g_dcFlyUs+=dcUs(fa,fb); } /* v103zi; v103zl timed */ ddrvTick(); /* v104d */ inqLog(0); /* v104q */
    if(g_f4>0){ g_f4--; rayTest(); } /* v39 */
    if(g_f5>0){ g_f5--; g_autoCover=!g_autoCover; if(!g_autoCover) for(int i=0;i<g_nobj;i++) if(g_obj[i]!=g_target) g_cv[i].st=0;
      puts_("AUTO COVER "); puts_(g_autoCover?"ON (all perception-linked infantry)":"OFF"); flush_(); }
    { static u32 lastA; u32 ta=GetTickCount(); if(g_autoCover && ta-lastA>3000){ lastA=ta; int nl=0, act=0; for(int i=0;i<g_nobj;i++){ if(g_kind[i]==2 && g_perc[i]) nl++; if(g_cv[i].st) act++; }
        puts_("AUTO-STATUS linked infantry="); int_(nl); puts_(" in cover mode="); int_(act); { int nt=0; u32 tn=GetTickCount(); for(int i=0;i<g_nobj;i++) if(g_thrH[i] && tn-g_thrT[i]<15000) nt++; puts_(" withThreat="); int_(nt); } puts_(" playerHandle="); hex_(g_playerHandle); puts_(" player="); hex_(g_player); flush_();
        for(int i=0;i<g_nobj;i++) if(g_perc[i]){ puts_("  AS in="); hex_(g_obj[i]); puts_(" perc="); hex_(g_perc[i]); puts_(" kind="); int_(g_kind[i]); puts_(" sold="); hex_(g_aiSoldier[i]);
          puts_(" st="); int_(g_cv[i].st); puts_(" lof="); int_(lofClear(i)); puts_(" pos="); int_(ownerMat(i)!=0);
          if(g_kind[i]==1){ float *sm=g_aiSoldier[i]?soldierMat(g_aiSoldier[i]):0; puts_(" | soldierMat="); hex_((u32)sm); /* v35: v34 log - shooter kept kind=1, no KIND-FIX */
            if(sm){ puts_(" spos="); flt_(sm[12]); puts_(","); flt_(sm[14]); }
            puts_(" tankMat="); hex_(g_ownerMat[i]); puts_(" age="); int_((int)(GetTickCount()-g_ownerTick[i]));
            if(g_ownerMat[i] && !IsBadReadPtr((void*)g_ownerMat[i],64)){ float *tm=(float*)g_ownerMat[i]; puts_(" tpos="); flt_(tm[12]); puts_(","); flt_(tm[14]);
              if(sm){ float ex=sm[12]-tm[12], ez=sm[14]-tm[14]; puts_(" dist="); flt_(__builtin_sqrtf(ex*ex+ez*ez)); } } }
          flush_(); } } } /* v33 detail; v32: v31 log had no handle until line 539 */
    if(pressed(4)){ g_freezeAll=!g_freezeAll; puts_("FREEZE ALL "); puts_(g_freezeAll?"ON":"OFF"); flush_(); } /* F6 */
  if(pressed(0)){ int r=selectLook(); if(r==0) selectNext(); else if(r<0) g_target=0; for(int k=0;k<8;k++){ g_wAddr[k]=g_wCnt[k]=0; } g_watchAddr=g_target?g_target+12:0; g_armReq=1; if(g_target){ g_takeover=4; puts_("TARGET SPINNING (F9 to test modes)"); flush_(); } } /* F8 */
  if(pressed(1)){ g_takeover = !g_target ? 0 : g_takeover==4 ? 1 : g_takeover==3 ? 5 : g_takeover==5 ? 0 : g_takeover+1; if(g_takeover==5){ g_cvState=0; { int q=idxOf(g_target); if(q>=0) g_cv[q].st=0; } puts_(g_perc[idxOf(g_target)]?"COVER-AI perception linked":"COVER-AI perception NOT linked yet"); flush_(); }                 /* F9 cycles modes */
    static const char *m[6]={"OFF","1 forward only","2 forward + yaw(idx0)=1","3 forward + lookX(idx4)=0.3","spin","5 COVER AI"};
    puts_("TAKEOVER "); puts_(m[g_takeover]); flush_(); }
  if(pressed(2)){ dumpTarget(); puts_("ALL BOTS:"); flush_(); for(int i=0;i<g_nobj;i++) if(g_isAI[i]) logPos(i); } /* F10 */
  if(pressed(3)){ g_trace=300; puts_("TRACE start"); flush_(); } /* F11 */
}

/* called from the stub before the original setInput body runs */
void onSetInput(u32 self, u32 ret, int idx, float *val){
  g_mainTid=GetCurrentThreadId();
  int ai = ret>=AI_LO && ret<AI_HI;
  int i; for(i=0;i<g_nobj && g_obj[i]!=self;i++){}
  /* v28: v27 log - table filled with 256 non-bot copies (caller 0x611070); only record bot objects */
  if(i==g_nobj && ai && g_nobj<MAXOBJ){ g_obj[g_nobj]=self; g_isAI[g_nobj]=(u8)ai; g_nobj++;
    puts_("NEW obj="); hex_(self); puts_(ai?" src=AI":" src=OTHER"); puts_(" caller="); hex_(ret); puts_(" idx="); int_(idx); flush_(); }
  else if(i<g_nobj && ai) g_isAI[i]=1;
  if(i<g_nobj && (extOn(i)||owned(i))){ g_bSet[i]++; g_bSetRa[i]=ret; g_bSetIdx[i]=(u32)idx; } /* v52: AI setInput on a bot under ctl */
  if(i<g_nobj && ai){ u32 mat=0; u8 kind=0;
    if(ret>=0x7B59C0 && ret<0x7B7110 && g_moveObj){ u32 *vt=*(u32**)g_moveObj; mat=(u32)((GetMat)vt[0x24/4])((void*)g_moveObj); kind=1; }
    if(mat){ if(g_ownerMat[i] && g_ownerMat[i]!=mat){ puts_("REMAP "); hex_(self); puts_(" "); hex_(g_ownerMat[i]); puts_("->"); hex_(mat); puts_(kind==2?" INFANTRY":" TANK"); flush_(); }
      /* v36: v35 log - all 4 'tank' bots had tankMat == their own soldierMat (same address): the tank path saw a soldier */
      /* v38: REVERSED. v37 log + user: the 2 bots relabeled this way were vehicles doing cover. Soldier matrix == vehicle matrix
         means the soldier is SEATED (its getter returns the vehicle matrix). Keep kind=1. */
      if(kind==1 && g_aiSoldier[i] && (u32)soldierMat(g_aiSoldier[i])==mat && g_kind[i]!=1){ puts_("SEATED "); hex_(self); puts_(" soldier matrix == vehicle matrix -> vehicle"); flush_(); }
      if(kind==1 && g_bseat[i]){ g_bseatKeep++; } else { g_ownerMat[i]=mat; g_kind[i]=kind; g_ownerTick[i]=GetTickCount(); } } }   /* v98 */
  poll();
  if(idx<0 || idx>=NUM_INPUT) return;
  if(ai && g_freezeAll && (idx==0||idx==3||idx==4||idx==5||idx==8)){ *val=0.0f; return; }
  if(self!=g_target){ /* v31: automatic cover AI for every perception-linked infantry bot; v34: isInf fixes tank mislabels */
    if(ai && g_wlock && idx>=14 && idx<=22 && *val!=0.0f){ int k=idxOf(self); if(k>=0 && isInf(k) && (g_wlock==1 || g_wlockBot[k])){ int ov=0; /* v66 */
        if(extOn(k)) for(int j=0;j<g_xN[k];j++) if(g_xSlot[k][j]==idx) ov=1;
        if(!ov){ *val=0.0f; g_wlockN++; } } }
    if(ai){ int k=idxOf(self); if((owned(k) && !extOn(k)) || (k<0 && brainHolds())){ *val=0.0f; ((float*)self)[3]=0.0f; g_ownZero++; return; }   /* v103x: + row-less AI */ /* v83 */ if(extOn(k)){ if(idx==4) *val=aimLX(k,g_extLook[k]); else if(idx==5) *val=aimLY(k,g_extLy[k]); else if(idx==8) *val=aimFire(k,g_extFire[k]); else if(idx==0){ int xs=0; for(int j=0;j<g_xN[k];j++) if(g_xSlot[k][j]==0){ *val=g_xVal[k][j]; xs=1; } if(!xs) *val=mvStr(k,0.0f); } /* v102h: ctlx slot 0 = vehicle steer (engine/wheel input c_PIYaw) also on this path */ else { int xs=0; for(int j=0;j<g_xN[k];j++) if(g_xSlot[k][j]==idx){ *val=g_xVal[k][j]; xs=1; } if(!xs && g_own==2 && owned(k) && idx!=3 && *val!=0.0f){ *val=0.0f; g_ownDeny++; } } ((float*)self)[3]=mvThr(k,g_extThr[k]); return; } } /* v48; v71 mv */
    if(ai && g_autoCover){ int k=idxOf(self); if(k>=0 && g_perc[k] && isInf(k)){ coverUpdate(k); CV *c=&g_cv[k];
        if(c->st){ if(idx==4) *val=c->look; else if(idx==0||idx==5||idx==8) *val=0.0f; ((float*)self)[3]=c->thr; } } }
    return; }
  { u32 t=GetTickCount(); if(t-g_lastPosLog>1000){ g_lastPosLog=t; int k=idxOf(self); if(k>=0){ puts_("POS resets/s="); int_((int)g_resetHits); puts_(" zeroing="); int_((int)g_resetZero); puts_(" thr="); flt_(((float*)self)[3]); flush_(); g_resetHits=g_resetZero=0;
      for(int w=0;w<8 && g_wAddr[w];w++){ puts_("  WRITER after="); hex_(g_wAddr[w]); puts_(" count="); int_((int)g_wCnt[w]); puts_(" last="); flt_(g_wVal[w]); flush_(); g_wCnt[w]=0; } logPos(k); } } }
  if(g_trace>0){ float *f=(float*)self;   /* v9: also catch writes that bypass setInput */
    if(g_snapOk) for(int k=0;k<NUM_INPUT;k++) if(f[k]!=g_snap[k]){ puts_("D slot="); int_(k); puts_(" "); flt_(g_snap[k]); puts_("->"); flt_(f[k]); flush_(); }
    g_trace--; puts_("T idx="); int_(idx); puts_(" val="); flt_(*val); puts_(" caller="); hex_(ret);
    puts_(" thr="); flt_(((float*)self)[3]); flush_(); if(!g_trace){ puts_("TRACE end"); flush_(); g_snapOk=0; } }
  if(ai){ g_aiWrote[idx>>5] |= 1u<<(idx&31); g_aiLast[idx]=*val; }
  if(ai && g_takeover==5){ int k=idxOf(self); if(k>=0) coverUpdate(k);
    if(g_cvState){ if(idx==4) *val=g_cvLook; else if(idx==0||idx==5||idx==8) *val=0.0f; ((float*)self)[3]=g_cvThr; } }
  else if(ai && g_takeover){ /* override the AI's own call */
    if(g_takeover==4){ if(idx==4) *val=1.0f; else if(idx==0||idx==3||idx==5||idx==8) *val=0.0f; } /* spin in place */
    else { float yaw=0.0f, look=0.0f;
      if(g_takeover==2) yaw=1.0f; else if(g_takeover==3) look=0.3f;
      if(idx==3) *val=1.0f; else if(idx==0) *val=yaw; else if(idx==4) *val=look;
      else if(idx==5 || idx==8) *val=0.0f; } }
  /* v10: v9 log showed soldiers get throttle (slot 3) set once per plan, then only lookX each frame;
     so hold slot 3 by writing it directly on every call for the target */
  if(ai && g_takeover && g_takeover!=5){ ((float*)self)[3] = (g_takeover==4) ? 0.0f : 1.0f; }
  if(g_trace>0){ /* setInput writes only when mask bit set */
    int on = idx<32 ? (*(u32*)(self+0xE0)>>idx)&1 : (*(u32*)(self+0xE4)>>(idx-32))&1; float *f=(float*)self; for(int k=0;k<NUM_INPUT;k++) g_snap[k]=f[k]; if(on) g_snap[idx]=*val; g_snapOk=1; }
}

__attribute__((naked)) void hookStub(void){
  __asm__ volatile(
    "pushal\n\t"
    "leal 40(%esp),%eax\n\t" "pushl %eax\n\t"   /* &value */
    "pushl 40(%esp)\n\t"                         /* idx    */
    "pushl 40(%esp)\n\t"                         /* return address */
    "pushl %ecx\n\t"                             /* this   */
    "call _onSetInput\n\t"
    "addl $16,%esp\n\t"
    "popal\n\t"
    "subl $0xf8,%esp\n\t"                        /* stolen: 81 EC F8 00 00 00 */
    "jmp *_g_ret\n\t");
}

__attribute__((naked)) void moveStubA(void){ __asm__ volatile(
  "movl %edx,_g_moveObj\n\t" "movl $0,_g_infMat\n\t" "subl $0x40,%esp\n\t" "movl (%edx),%eax\n\t" "jmp *_g_retA\n\t"); }
/* v21: probe the AI's perception. 0x7B3930 = BAPConObjectVisible, 0x7B0D90 = BAPConObjectLineOfFire:
   ecx = condition (target handle at +8), [esp+4] = bot object, result in al, ret 4.
   Handles: low16 = index, high16 = generation, table base = **(0xA786F0), 8-byte entries, gen word at +6. */
u32 g_cCond, g_cBot, g_cRet, g_cKind; u32 g_retV=0x7B3935, g_retL=0x7B0D95;
static u32 resolveHandle(u32 h){ u32 i=h&0xFFFF; if(!i) return 0; u32 tb=*(u32*)0xA786F0; if(!tb || IsBadReadPtr((void*)tb,4)) return 0;
  u32 base=*(u32*)tb; u32 e=base+i*8-8; if(IsBadReadPtr((void*)e,8) || *(unsigned short*)(e+6)!=(h>>16)) return 0; return *(u32*)e; }
void onCond(u32 res){ u32 h=*(u32*)(g_cCond+8), o=resolveHandle(h); int k; g_cTot++;
  { u32 B=g_cBot, vt=*(u32*)B; if(inRdata(vt) && inText(*(u32*)(vt+0xCC))){ u32 own=resolveHandle(((Fn0)*(u32*)(vt+0xCC))((void*)B)), r=realOf(own);
      if(r) for(int i=0;i<g_nobj;i++) if(g_aiSoldier[i]==r && g_perc[i]!=B){ g_perc[i]=B; puts_("LINK perc="); hex_(B); puts_(" input="); hex_(g_obj[i]); puts_(" diff="); hex_(B-g_obj[i]); flush_();
 break; }
      /* v26: v25 log - for all 22 linked bots, *(perc+4) == input object */
      if(r && r!=g_player && !IsBadReadPtr((void*)(B+4),4)){ u32 in=*(u32*)(B+4); int i=idxOf(in);
        if(i<0 && in && !IsBadReadPtr((void*)in,0xE8) && g_nobj<MAXOBJ){ i=g_nobj++; g_obj[i]=in; puts_("NEW obj="); hex_(in); puts_(" src=AI (perception)"); flush_(); }
        if(i>=0){ g_isAI[i]=1; g_perc[i]=B; g_aiSoldier[i]=r; if(!g_kind[i]) g_kind[i]=2; } }
      if(r){ int q; for(q=0;q<g_npB && g_pB[q]!=B;q++){} if(q==g_npB && g_npB<64){ g_pB[q]=B; g_pSold[q]=r; g_npB++;
          puts_("PERC-BOT "); hex_(B); puts_(" soldier="); hex_(r); puts_(" vt="); hex_(vt);
          { u32 in4=IsBadReadPtr((void*)(B+4),4)?0xFFFFFFFF:*(u32*)(B+4); int ii=idxOf(in4); puts_(" perc+4="); hex_(in4); puts_(" idx="); int_(ii); /* v33: v32 log - engaging bots never linked */
            if(ii>=0){ puts_(" kind="); int_(g_kind[ii]); puts_(" percSet="); int_(g_perc[ii]==B); } puts_(" isPlayer="); int_(r==g_player); } flush_(); } else if(q<g_npB) g_pSold[q]=r; } } }
  if(g_cKind==2 && (res&0xFF) && o){ int i; for(i=0;i<g_nobj && g_perc[i]!=g_cBot;i++){} /* v37 */
    if(i<g_nobj){ if(g_cv[i].st==0 || g_thrH[i]==h){ if(g_thrH[i]!=h && g_thrH[i]==0){ puts_("THREAT first in="); hex_(g_obj[i]); puts_(" handle="); hex_(h); flush_(); } g_thrH[i]=h; g_thrT[i]=GetTickCount(); } } }
  if(g_player && realOf(o)==g_player && g_playerHandle!=h){ g_playerHandle=h; puts_("PLAYER handle="); hex_(h); flush_(); }
  { int t; for(t=0;t<g_nt && g_tObj[t]!=o;t++){} if(t==g_nt && g_nt<64){ g_tObj[t]=o; g_tVt[t]=(o && !IsBadReadPtr((void*)o,4))?*(u32*)o:0; g_nt++; }
    if(t<g_nt){ if(g_cKind==1){ g_tV[t]++; if(res&0xFF) g_tVT[t]++; } else { g_tL[t]++; if(res&0xFF) g_tLT[t]++; } } }
  for(k=0;k<g_npb && g_pb[k]!=g_cBot;k++){} if(k==g_npb){ if(g_npb>=32) return; g_pb[k]=g_cBot; g_pbVt[k]=*(u32*)g_cBot; g_npb++; }
  int isP = g_player && (o==g_player || (o && !IsBadReadPtr((void*)(o+0x20),4) && *(u32*)(o+0x20)==g_player));
  if(!isP){ g_other[k]++; return; }
  if(g_cKind==1){ g_pv[k]++; if(res&0xFF) g_pvT[k]++; } else { g_pl[k]++; if(res&0xFF) g_plT[k]++; } }
__attribute__((naked)) void condPost(void){ __asm__ volatile(
  "pushal\n\t" "pushl %eax\n\t" "call _onCond\n\t" "addl $4,%esp\n\t" "popal\n\t"
  "pushl _g_cRet\n\t" "movl $0,_g_cRet\n\t" "ret\n\t"); }
#define COND_STUB(name,kind,back) __attribute__((naked)) void name(void){ __asm__ volatile( \
  "cmpl $0,_g_cRet\n\t" "jne 1f\n\t" "movl %ecx,_g_cCond\n\t" "movl 4(%esp),%eax\n\t" "movl %eax,_g_cBot\n\t" \
  "movl $" #kind ",_g_cKind\n\t" "movl (%esp),%eax\n\t" "movl %eax,_g_cRet\n\t" "movl $_condPost,(%esp)\n\t" \
  "1:\n\t" "movl 0xA78680,%eax\n\t" "jmp *_" #back "\n\t"); }
COND_STUB(visStub,1,g_retV)
COND_STUB(lofStub,2,g_retL)
/* v53: 0x7AE440 BAPConWeaponMagAmmo (tag 0x7AE454), prologue A1 80 86 A7 00 like the LOF condition. Static: W=[[cond+8]+8];
   W->vt[0x28](); r=W->vt[0x30](); mag=*(int*)[r+4] is compared with [[cond+0x10]+8]. Assumed [esp+4]=perception B as in LOF/Visible
   (UNVERIFIED: weapLinked counts it). Cache W per bot so ammo can be read while the native plan is paused. */
u32 g_wcCond, g_wcB, g_retW=0x7AE445;
/* v55: v54 brain run - DLL stopped at ~23:47:09 while 14 FIGHT bots got botrep 1/s; botrep called W->vt30 on a CACHED W (possibly freed after
   death/weapon switch; cause UNVERIFIED). Now vt30 is called only here, inside the game's own call to this condition (W valid), and the
   int* is cached; botrep only reads it (IsBadReadPtr) and only while the bot's soldier object is unchanged. */
static u32 g_magPtr[MAXOBJ], g_weapSo[MAXOBJ];
void onWeap(void){ g_weapCalls++; u32 B=g_wcB, c=g_wcCond; if(!B||IsBadReadPtr((void*)B,8)||!c||IsBadReadPtr((void*)(c+8),4)) return;
  int k=idxOf(*(u32*)(B+4)); if(k<0) return; u32 a=*(u32*)(c+8); if(!a||IsBadReadPtr((void*)(a+8),4)) return;
  u32 W=*(u32*)(a+8); if(!callable(W,0x30)) return; g_weapLinked++; g_weap[k]=W;
  u32 r=((Fn0)*(u32*)(*(u32*)W+0x30))((void*)W); if(!r||IsBadReadPtr((void*)(r+4),4)) return; u32 p=*(u32*)(r+4); if(!p||IsBadReadPtr((void*)p,4)) return;
  g_magPtr[k]=p; g_weapSo[k]=g_aiSoldier[k]; }
static int magAmmo(int k,int *out){ u32 p=g_magPtr[k]; if(!p || g_weapSo[k]!=g_aiSoldier[k] || IsBadReadPtr((void*)p,4)) return 0; *out=*(int*)p; return 1; }
__attribute__((naked)) void weapStub(void){ __asm__ volatile(
  "movl %ecx,_g_wcCond\n\t" "movl 4(%esp),%eax\n\t" "movl %eax,_g_wcB\n\t" "pushal\n\t" "call _onWeap\n\t" "popal\n\t"
  "movl 0xA78680,%eax\n\t" "jmp *_g_retW\n\t"); }
/* v56: template recorder. 0x5091C0 (ecx = interface id from [0x8DCDxx]) = (*0x97D768)->vt44() (active template) -> vt28(id) -> interface.
   Every ObjectTemplate property getter/setter calls it (static). Record (caller return address, id, interface, template) for callers in
   0x4C0000-0x560000 so Python can read each property at the address the game really wrote (v55: guessed template+offset gave garbage). */
#define TPLMAX 16384
u32 g_tRet, g_tId, g_tOut, g_retT=0x5091C9; static u32 g_tpl[TPLMAX][4]; static int g_ntpl, g_tplDrop;
void onTpl(void){ u32 c=g_tRet; if(c<0x4C0000 || c>=0x560000 || !g_tOut) return;
  u32 am=*(u32*)0x97D768; u32 tpl=0; if(callable(am,0x44)) tpl=((Fn0)*(u32*)(*(u32*)am+0x44))((void*)am);
  for(int k=g_ntpl-1;k>=0 && k>=g_ntpl-64;k--) if(g_tpl[k][0]==c && g_tpl[k][2]==g_tOut) return;   /* recent duplicate */
  if(g_ntpl>=TPLMAX){ g_tplDrop++; return; } u32 *r=g_tpl[g_ntpl++]; r[0]=c; r[1]=g_tId; r[2]=g_tOut; r[3]=tpl; }
__attribute__((naked)) void tplPost(void){ __asm__ volatile(
  "movl %eax,_g_tOut\n\t" "pushal\n\t" "call _onTpl\n\t" "popal\n\t" "pushl _g_tRet\n\t" "movl $0,_g_tRet\n\t" "ret\n\t"); }
__attribute__((naked)) void tplStub(void){ __asm__ volatile(
  "cmpl $0,_g_tRet\n\t" "jne 1f\n\t" "movl %ecx,_g_tId\n\t" "movl (%esp),%eax\n\t" "movl %eax,_g_tRet\n\t" "movl $_tplPost,(%esp)\n\t"
  "1:\n\t" "pushl %esi\n\t" "movl %ecx,%esi\n\t" "movl 0x97D768,%ecx\n\t" "jmp *_g_retT\n\t"); }
u32 g_tplRows(int k,int j){ return g_tpl[k][j]; } int g_tplCount(void){ return g_ntpl; } int g_tplDropped(void){ return g_tplDrop; }
static int tplName(u32 tpl,char *out,int max){ if(!tpl||IsBadReadPtr((void*)(tpl+0xC),0x18)) return 0; u32 n=*(u32*)(tpl+0x1C), cap=*(u32*)(tpl+0x20);
  if(n==0||n>=(u32)max) return 0; const char *p= cap<16 ? (const char*)(tpl+0xC) : *(const char**)(tpl+0xC); if(IsBadReadPtr(p,n)) return 0;
  for(u32 i=0;i<n;i++) out[i]=p[i]; out[n]=0; return (int)n; } /* name SSO at +0xC (weapdump v55: Mp18, K98, No4, MG42 read there) */
/* v57: damage probe. 0x4AEB60 = hit handler (this=ebx); damage path 0x4AEF33-0x4AEFCA (static, 2026-10-26):
   k = v + (1-v)*sinClamp(pi/2*a) with v = X->vt44(), X=0x484900() at [E+0x4C]; a = |dot(arg3,arg4)| at [E+0x44];
   cell = MaterialManager(*0x97AC08)->vt4C(matA=[E+0x50], matB=[E+0x54]) = cell[att(A)][def(B)] at [E+0x18];
   proj = 0x542E80(this=esi projectile, matA, hitpos) = materialDamage(A) x distance falloff (ST0 at 0x4AEFB0);
   damage = proj*cell*k -> [E+0x14] (applied when > 0.01). Patch 0x4AEFB0 (D8 4C 24 18 8B 54 24 44 = fmul [esp+18]; mov edx,[esp+44]),
   E = esp there. Read-only: copies values to a ring buffer, then replays the two instructions. */
#define DMGMAX 256
u32 g_dE, g_dEsi, g_retDmg=0x4AEFB8; float g_dProj; static u32 g_dmg[DMGMAX][11]; static int g_ndmg, g_dmgTotal;
/* v65 (2026-10-26, user: per-shooter hits + health): copy the first 0x200 bytes of the projectile (esi) per hit, so the shooter
   (owner field, offset UNKNOWN yet) can be found by matching against known bot objects ('dmgp <k>' returns row k). Read-only. */
#define DMGP_DW 128
static u32 g_dmgP[DMGMAX][DMGP_DW]; static u32 g_dmgT[DMGMAX];
void onDmg(void){ u32 E=g_dE; if(IsBadReadPtr((void*)E,0x58)) return; int slot=g_ndmg; u32 *r=g_dmg[g_ndmg]; g_ndmg=(g_ndmg+1)%DMGMAX; g_dmgTotal++;
  g_dmgT[slot]=GetTickCount();
  { u32 P=g_dEsi; if(P && !IsBadReadPtr((void*)P,DMGP_DW*4)){ for(int j=0;j<DMGP_DW;j++) g_dmgP[slot][j]=((u32*)P)[j]; } else g_dmgP[slot][0]=0; } /* v65 */
  u32 h=*(u32*)(E+0x40), x=*(u32*)(E+0x4C);
  r[0]=*(u32*)(E+0x50); r[1]=*(u32*)(E+0x54); r[2]=*(u32*)&g_dProj; r[3]=*(u32*)(E+0x18); r[4]=*(u32*)(E+0x14); r[5]=*(u32*)(E+0x44);
  r[6]=h; r[7]=(h && !IsBadReadPtr((void*)h,4)) ? *(u32*)h : 0; r[8]=x; r[9]=(x && !IsBadReadPtr((void*)x,4)) ? *(u32*)x : 0; r[10]=g_dEsi; }
__attribute__((naked)) void dmgStub(void){ __asm__ volatile(
  "fstps _g_dProj\n\t" "movl %esp,_g_dE\n\t" "movl %esi,_g_dEsi\n\t" "pushal\n\t" "call _onDmg\n\t" "popal\n\t"
  "flds _g_dProj\n\t" "fmuls 0x18(%esp)\n\t" "movl 0x44(%esp),%edx\n\t" "jmp *_g_retDmg\n\t"); }
int g_dmgCount(void){ return g_dmgTotal; } u32 g_dmgRow(int k,int j){ return g_dmg[k][j]; }
u32 g_dmgProj(int k,int j){ return g_dmgP[k][j]; } u32 g_dmgTime(int k){ return g_dmgT[k]; }
u32 g_keepMove;
void onReset(void){ g_keepMove = (g_resetThis==g_target && g_target && g_takeover && g_takeover!=4);
  if(!g_keepMove && g_resetThis!=g_target){ int k=idxOf(g_resetThis); if(extOn(k) || (g_autoCover && k>=0 && g_cv[k].st)) g_keepMove=1; } /* v31, v48 */ if(g_resetThis==g_target && g_target){ g_resetHits++; if(g_resetFlag&0xFF) g_resetZero++; } }
__attribute__((naked)) void resetStub(void){ __asm__ volatile(   /* 0x7B4FD0 InfanteryControl: ecx=input obj, dl=zero-movement flag */
  "movl %ecx,_g_resetThis\n\t" "movl %edx,_g_resetFlag\n\t" "pushal\n\t" "call _onReset\n\t" "popal\n\t" "cmpl $0,_g_keepMove\n\t" "je 2f\n\t" "xorl %edx,%edx\n\t" "2:\n\t"
  "movl 0xA78680,%eax\n\t" "jmp *_g_retD\n\t"); }
/* v13: 0x7B5420 (InfanteryControl) gets the soldier's input object in edx (mov edi,edx) and writes
   throttle [edi+0xC] itself at 0x7B5824 / 0x7B585E (v12 watchpoint). Wrap it: run it, then fix up. */
void onInfPost(void){ u32 in=g_infInput; int k=idxOf(in);
  /* v16: v15 log showed edi object's vtable 0x93A280 is an AI wrapper; its getter 0x7A5FE0 does
     ecx=[ecx+0x20]; jmp [vt+0x1C]. So the world soldier object = [wrapper+0x20]. */
  if(g_infSoldier && !IsBadReadPtr((void*)(g_infSoldier+0x20),4)){ u32 real=*(u32*)(g_infSoldier+0x20);
    if(real && !IsBadReadPtr((void*)real,4)){ u32 vt=*(u32*)real, d=g_infMat-real;
      if(!g_soldierVt){ g_soldierVt=vt; g_matDelta=d; puts_("SOLDIER object vtable="); hex_(vt); puts_(" getter="); hex_(*(u32*)(vt+0x1C)); puts_(" matrix offset="); hex_(d); flush_(); }
      else if(vt!=g_soldierVt){ if(g_deltaBad++<8){ puts_("SOLDIER differs vt="); hex_(vt); puts_(" off="); hex_(d); flush_(); } }
      g_infSoldier=real; } }
  if(k<0 && g_nobj<MAXOBJ){ k=g_nobj++; g_obj[k]=in; puts_("NEW obj="); hex_(in); puts_(" src=AI (infantry)"); flush_(); }
  if(k>=0){ g_aiSoldier[k]=g_infSoldier; g_isAI[k]=1; g_ownerMat[k]=g_infMat; g_kind[k]=2; g_ownerTick[k]=GetTickCount(); }
  if(extOn(k)) g_bInf[k]++; /* v52 */
  if(in!=g_target && (extOn(k)||owned(k)) && (*(u32*)(in+0xE0)&8)) ((float*)in)[3]= extOn(k) ? mvThr(k,g_extThr[k]) : 0.0f; /* v48; v71 */
  else if(in!=g_target && g_autoCover && k>=0 && g_cv[k].st && (*(u32*)(in+0xE0)&8)) ((float*)in)[3]=g_cv[k].thr; /* v31 */
  if(in==g_target && g_takeover && (*(u32*)(in+0xE0)&8)){ if(g_takeover==5){ if(g_cvState) ((float*)in)[3]=g_cvThr; } else ((float*)in)[3] = (g_takeover==4) ? 0.0f : 1.0f; } }
__attribute__((naked)) void infPost(void){ __asm__ volatile(
  "pushal\n\t" "call _onInfPost\n\t" "popal\n\t" "pushl _g_infRet\n\t" "movl $0,_g_infRet\n\t" "ret\n\t"); }
__attribute__((naked)) void moveStubC(void){ __asm__ volatile(
  "movl 4(%esp),%eax\n\t" "movl %eax,_g_infMat\n\t" "movl %edx,_g_infInput\n\t" "movl %edi,_g_infSoldier\n\t"
  "cmpl $0,_g_infRet\n\t" "jne 1f\n\t"
  "movl (%esp),%eax\n\t" "movl %eax,_g_infRet\n\t" "movl $_infPost,(%esp)\n\t"
  "1:\n\t" "movl $0,_g_moveObj\n\t" "subl $0x44,%esp\n\t" "movl 0xA78680,%eax\n\t" "jmp *_g_retC\n\t"); }
__attribute__((naked)) void moveStubB(void){ __asm__ volatile(
  "movl %ecx,_g_moveObj\n\t" "movl $0,_g_infMat\n\t" "subl $0xbc,%esp\n\t" "jmp *_g_retB\n\t"); }
/* v51: per-bot action-plan executor. 0x78C340 = vtable 0x938DC8 slot 3 of BAPInterpreter (tag "AIPlanInterpreter\BAPInterpreter.cpp"
   at 0x78C35D). __thiscall exec(action a1, X a2, u8 *a3, u8 *a4), ret 0x10. Native early-out (static, 0x78C373-0x78C393):
   if X->vt[0x134]() then *a4=0,*a3=1, return 1 (mode 1 copies it). Unsupported action type (0x78C3FE-0x78C40F): *a4=1,*a3=0,
   return 0 (mode 2 copies it). UNVERIFIED: that X is the perception object B (its vtable 0x936690 has getters at 0x8/0xDC/0x13C
   and 0x742BB0 at 0x134); planrep counts X+4 == known bot input. Actions (e.g. TurnTowardsObject 0x7B08B0) only compute data;
   action+0x38 = B there. Skipping also skips our usual ctl write points (setInput / 0x7B5420), so skipped bots get ctl written here. */
u32 g_pThis, g_pRet, g_pA1, g_pA2, g_pA3, g_pA4, g_pSkip, g_retP=0x78C346;
static void tally(u32 *k,u32 *n,int cap,u32 v){ for(int i=0;i<cap;i++){ if(k[i]==v){ n[i]++; return; } if(!k[i]&&!n[i]){ k[i]=v; n[i]=1; return; } } }
/* v97 JUMP (step 5a): Action = slot 9 = jump (soldier handler 0x500654: standing, ground contact, touching). AI input objects have mask
   bit 9 CLEAR (vehprobe vp1: 43/43 bots), so the encoder 0x484151 never sends it. 'jump i ms' sets mask bit 9 on that bot's input object
   (kept set; the own-2 zeroing then clears slot 9 every AI tick) and holds slot 9 = 1 until ms run out, written here at the AI-tick cadence
   like the ctlx slots. Measured human jump (jr1): rise 0.92 m, airtime 0.73 s, horizontal speed kept. */
static void jumpWrite(int k,float *in){ if(!g_jumpUntil[k]) return; u32 t=GetTickCount();
  if((int)(g_jumpUntil[k]-t)>0){ *(u32*)(g_obj[k]+0xE0)|=0x200u; in[9]=1.0f; g_jumpW++; } else { in[9]=0.0f; g_jumpUntil[k]=0; } }
static void ctlWrite(int k){ float *in=(float*)g_obj[k]; u32 m=*(u32*)(g_obj[k]+0xE0);
  if(owned(k) && (g_own==2 || !extOn(k))){ for(int s=0;s<NUM_INPUT;s++){ if(s==28||s==29){ g_dpSkip28++; continue; }   /* v93: Lie/Crouch belong to the game's
        pose controller 0x7438E0 (writes input+0x70/+0x74 directly every frame, driven by 'dpose'); zeroing them here flipped crouch every AI tick */
      u32 mm=*(u32*)(g_obj[k]+(s<32?0xE0:0xE4)); if(mm&(1u<<(s&31))) in[s]=0.0f; }
    { u32 B=g_perc[k]; int w=g_dpWant[k];   /* v93: keep the wanted pose - something else changed B+0x22C (counted) */
      if(w>=1 && w<=3 && B && !IsBadReadPtr((void*)B,0x238) && *(u32*)B==0x936690u && *(int*)(B+0x22C)!=w && !*(u8*)(B+0x234)){ *(int*)(B+0x22C)=w; g_dpFix++; } }
    jumpWrite(k,in); gheatWrite(k,in); if(!extOn(k)) return; }   /* v83 own; v97 jump; v102 gheat */
  if(m&(1u<<3)) in[3]=mvThr(k,g_extThr[k]); if(m&(1u<<4)) in[4]=aimLX(k,g_extLook[k]); if(m&1u) in[0]=mvStr(k,0.0f); if(m&(1u<<5)) in[5]=aimLY(k,g_extLy[k]); if(m&(1u<<8)) in[8]=aimFire(k,g_extFire[k]);
  for(int j=0;j<g_xN[k];j++){ int sl=g_xSlot[k][j]; if(sl==28||sl==29) continue;   /* v93: no ctlx on Lie/Crouch (pose controller owns them) */
    u32 mm=*(u32*)(g_obj[k]+(sl<32?0xE0:0xE4)); if(mm&(1u<<(sl&31))) in[sl]=g_xVal[k][j]; }
  jumpWrite(k,in); gheatWrite(k,in); }
/* v104d DIRECT DRIVE (USER s8t120 'I drove the submarine around so you can study that'; FACT [V s8t120 logs]: the Sub7C driver row 6 got ctl
   thr +1 / rudder from the brain for 3.5 min, spd 0.0 all along, and VEHIN never listed it = its input object slots 0 / 3 stayed 0. ctl reaches a
   seated bot only through ctlWrite (onPlan = a native plan action of that bot) or the setInput hook (AI code writing an input) - neither runs
   for a sub driver: the subs have no aiTemplate in the base game and the level-attached one (s8t119) changed nothing). 'ddrv i 1': every
   poll (>= 8 ms) while the row is seated and its ctl is live, mask bits 0 / 1 / 3 / 8 are set and ctlWrite writes the slots, as flyOut does
   for planes (planes fly that way [V]). Cleared by 'ddrv i 0' or when the row leaves its seat. */
/* v104e INPUT SEND (s8t123 SUBWATCH FACT [V]: DR0 on input slot 3 - a moving Fletcher driver's slot is read ~30x/s at 0x483FD0 = the input
   encoder 0x483E70, reached through 0x7420D0 from the AI plan run (chain 0x7440AF > 0x7420E4); a Sub7C driver's slot (= 1.000) was read only by
   the DLL - the encoder never ran for it. [V static]: 0x7420D0 __thiscall(wrapper = [B+0xB4], input object) ret 4 encodes the input (24 bytes)
   and queues it on the player [wrapper] -> [P+0x180] via 0x484890 (= how an AI player's input reaches its vehicle; the only other caller found:
   0x743500, from an AI movement action). A sub driver has no AI vehicle plan, so nothing queues its input. Now: ddrv rows queue it here, every
   >= 30 ms (the Fletcher's ~30 Hz). Checks: B vt 0x936690, B+4 == the row's input object, P vt 0x8C44B0, [P+0x180] readable. */
typedef void (__attribute__((thiscall)) *SendIn)(void*, void*);
static void ddrvSend(int k, u32 in){ u32 t=GetTickCount(); if(t-g_ddrvT[k]<30u) return; g_ddrvT[k]=t;
  u32 B=g_perc[k], w=0, P=0, q=0; int st=0;
  if(!B || IsBadReadPtr((void*)B,0xB8) || *(u32*)B!=0x936690u) st=1;
  else if(*(u32*)(B+4)!=in) st=2;
  else { w=*(u32*)(B+0xB4); if(!w || IsBadReadPtr((void*)w,4)) st=3; else { P=*(u32*)w; if(!P || IsBadReadPtr((void*)P,0x184) || *(u32*)P!=0x8C44B0u) st=4; else { q=*(u32*)(P+0x180); if(!q || IsBadReadPtr((void*)q,0x10)) st=5; } } }
  if(!st){ ((SendIn)0x7420D0u)((void*)w,(void*)in); g_ddrvS++; } else g_ddrvSF++;
  if(g_ddrvLog[k]<3 && (st || !g_ddrvLog[k])){ g_ddrvLog[k]++; int tp0=g_toPkt; g_toPkt=0; puts_("DDRVSEND row "); int_(k); puts_(st?" FAIL stage ":" ok"); if(st) int_(st);
    puts_(" (1 B 2 B+4 3 wrapper 4 player 5 queue) B "); hex_(B); puts_(" w "); hex_(w); puts_(" P "); hex_(P); puts_(" q "); hex_(q); flush_(); g_toPkt=tp0; } }
static void ddrvTick(void){ static long long last; long long now; if(!g_ddrvOn || !g_flyQpf) return;
  QueryPerformanceCounter(&now); if((u32)(now-last) < g_flyQpf/125u) return; last=now;
  for(int k=0;k<g_nobj;k++){ if(!g_ddrv[k]) continue; if(!g_isAI[k] || !g_bseat[k]){ g_ddrv[k]=0; continue; } if(!extOn(k)) continue;
    u32 o=g_obj[k]; if(!o || IsBadWritePtr((void*)o,0xE8)) continue; *(u32*)(o+0xE0)|=(1u<<0)|(1u<<1)|(1u<<3)|(1u<<8); ctlWrite(k); g_ddrvW++;
    ddrvSend(k,o); } }
/* v104q INPUT QUEUE FILL (USER 2026-11-19: 'bots get half the player's speed' - FH tanks / half-tracks on full throttle in a straight line:
   Panzer II median 3.2 m/s, 7tp 2.5, Hanomag 4.1 vs 13.8 m/s for human drivers (physics_FH.json); base-game tanks 4.5).
   FACTS [V static BF1942.exe]: 0x4B6C20 runs every server frame over all players and calls 0x4B6A30(P, t) for each (call at 0x4B6C75).
   0x4B6A30 takes ONE input per call from the player's queue [P+0x180] (list +4, count +8): queue empty (count 0) -> the decoded 'last'
   input is ZEROED (rep stos 0x37 dwords at 0x4B6AA1 / 0x4B6AB7) and applied = no throttle / steer / fire that frame; else the front entry
   is decoded (0x4913A0) and popped (0x491910). The queue is held at <= 4 entries (0x4B6980 loop, 0x412340 > 4 -> pop). An AI player's
   input reaches the queue only through 0x7420D0 (encode 0x483E70 + push 0x484890) from its native AI plan run - [V s8t123 SUBWATCH] ~30 Hz
   for a Fletcher driver; a human's input is pushed every frame (0x484820 from 0x490502). So a brain-driven vehicle got its throttle only
   on the frames the plan run had queued one [U: the frame rate / plan rate in a live game - INQ lines measure it]. Now: before 0x4B6A30
   runs for a player whose bot row is brain-seated (g_bseat) with its ctl live (extOn) and the queue is EMPTY, the row's current controls
   are written to its input object (ctlWrite) and queued (0x7420D0) - one input per server frame, as a human's. 'inqfill 0|1|2' (default 1; 2 = planes in a fly mode too),
   'inqstat' = counts; INQ line in BF42AI.log every 20 s. Checks as ddrvSend: B vt 0x936690, B+4 == input object, P vt 0x8C44B0, queue
   readable. Rows cached every 100 ms. */
static int inqFlying(int k){ for(int f=0;f<FLYMAX;f++) if(g_fly[f].k==k && g_fly[f].mode) return 1; return 0; }
/* v106w FLYFEED (s8t484; USER round 2026-12-20 18:39 FH Alpenfestung: no bot ever lifted the Flettner off - 'HELI bot30 Flettner sortie 10:
   LIFT-OFF FAIL - no ready in 35 s (DLL m 6 ph 0 h 2.4 signs (0, 0, 0))'). FACTS [V replay 20261220-183913 'g' engine records]: the human entered
   Flettner 755 at 63.6 s - Flettner_HoverEngine 40 -> 100 rpm in 0.6 s, Flettner_Engine 0 -> 200 rpm in 1.1 s, +0.35 m after 0.9 s, +27 m after
   6 s; bot30 (pid 224) sat in Flettner 1751 from 419.2 to 462 s - both engines stayed at 40 / 0 rpm all 43 s. [V BF42AI.log, same seconds]:
   'FLY 30 m6 ph0 heli tick ... h 2.440' x 18 and 'VEHIN bot 30 kind 2 ext 1 extThr 1.000 ... in3 1.000 in0 0.000 aiSetInput +0' = the full
   throttle of heliStep's phase 0 WAS in the bot's input object and never reached the engines. [V FH Objects/Vehicles/Air/Flettner/Objects.con]:
   the PlayerControlObject has no ObjectTemplate.aiTemplate line (in FH's Air folder: Flettner, Betty, MXY-7(Baka), the Remote* bombers; every
   EoD helicopter and every other FH plane has one). [V static, v104e / v104q notes above]: an AI player's input reaches its vehicle only as a
   queue entry (0x7420D0 from its native AI plan run); a vehicle with no AI template gets no plan run (the v104d submarines: same signature,
   'in3 1.000 ... spd 0.0'), 0x4B6A30 finds the queue empty and applies a ZEROED input that frame. The v104q fill left out every row in a DLL
   fly mode (inqfill 1). NOW: a row in a fly mode is watched too; while the game queues its input nothing changes (no fill, no front rewrite -
   as v106v); once its queue was empty FLYFEED_N server frames running (= nothing feeds it), the fly controls (flyOut's slots 0 / 1 / 2 / 3 / 8 /
   23, mask bits set) are written and queued, one entry per server frame as a human's. Lines 'FLYFEED row k m6 ...' (one per flight), count in
   the INQ line. switches.txt 'flyfeed = 0' = v106v. [D, not yet played] */
#define FLYFEED_N 3
static FLY *flyOf(int k){ for(int f=0;f<FLYMAX;f++) if(g_fly[f].k==k && g_fly[f].mode) return &g_fly[f]; return 0; }
static int gunRow(int k){ return g_gunFeed && (g_gunStarve[k] || g_extLook[k]!=0.0f || g_extLy[k]!=0.0f || g_extFire[k]!=0.0f); }   /* v107f: a seat that is being aimed */
static void inqRefresh(void){ g_inqN=0;
  for(int k=0;k<g_nobj;k++) if(!g_bseat[k]) g_gunStarve[k]=g_gunFeedLog[k]=0;   /* v107f GUNFEED: per stay in a seat */
  for(int k=0;k<g_nobj && g_inqN<64;k++){ if(!g_isAI[k] || !g_bseat[k] || !extOn(k)) continue;
    int fly_=inqFlying(k); if(!fly_){ g_inqStarve[k]=0; g_flyFeedLog[k]=0; }
    if(g_inqOn<2 && fly_ && !g_flyFeed) continue;   /* planes flown by the fly modes only with 'inqfill 2' (their controller was tuned on the old input rate [U]); v106w FLYFEED: watched, fed only when starved */
    u32 in=g_obj[k], B=g_perc[k]; if(!in || !B || IsBadReadPtr((void*)B,0xB8) || *(u32*)B!=0x936690u || *(u32*)(B+4)!=in) continue;
    u32 w=*(u32*)(B+0xB4); if(!w || IsBadReadPtr((void*)w,4)) continue; u32 P=*(u32*)w;
    if(!P || IsBadReadPtr((void*)P,0x184) || *(u32*)P!=0x8C44B0u) continue;
    g_inqP[g_inqN]=P; g_inqW[g_inqN]=w; g_inqIn[g_inqN]=in; g_inqK[g_inqN]=k; g_inqFly[g_inqN]=(u8)(fly_ && g_inqOn<2); g_inqN++; } }
/* v104r QUEUE FRONT REWRITE (USER 2026-11-20 FH quick test: 'AI tanks ... idling and driving in small circles' vs the player's Panzer II
   driving 'quickly and effectively'). FACTS: [V live INQSTAT, v104q] the queue of every brain-driven vehicle row was never empty ('queued 7459
   empty 0') -> the v104q fill never ran and was not the cause; [V bf42brain.log] bot Panzer IIs at throttle +1 held 3.1-3.5 m/s (median 3.1
   at every steer size, max 4.7) vs the human's 10-11 m/s on the same map. [V static BF1942.exe] the encoder 0x483E70 writes slot s as
   (clamp(v/16, -1, 1) + 1) x 0.5 x 4095 when its mask bit (input+0xE0) is set and as 0.0 when it is NOT; the decoder 0x4913A0 zeroes the
   input object and decodes every slot from the 12-bit shorts (no mask in the entry); 0x484890 links a 0x20-byte node (data at +8, 24 bytes,
   stamp at data +0x14) before the list sentinel [q+4] -> the front entry = [sentinel]. So an entry queued by the native plan run while
   slot 3's mask bit was clear carries throttle 0 whatever the brain commanded (the setInput hook forces slot 3 only while the bit is set).
   [U] how many entries that is - this probe counts it. Now, for every brain-driven DRIVER row (ctl live, a ctlx slot 0 = the brain steers it,
   not in a DLL fly mode unless inqfill 2), before 0x4B6A30 decodes the front entry: its slot 3 short = the brain's throttle (mvThr) and
   slot 0 = the brain's steer (ctlx 0), encoded as 0x483E70 does (truncation as its _ftol). Counts per row: entries, throttle ~0, throttle
   off the brain's by > 0.05, steer off by > 0.05 (all BEFORE the rewrite). 'inqfix 0|1' (default 1); counts in the INQ line and 'inqstat'. */
static int encQ(float v){ v/=16.0f; if(v>1.0f) v=1.0f; if(v<-1.0f) v=-1.0f; return (int)((v+1.0f)*0.5f*4095.0f); }
static float decQ(unsigned v){ return ((float)v/4095.0f*2.0f-1.0f)*16.0f; }
static int xSlot0(int k, float *v){ for(int j=0;j<g_xN[k];j++) if(g_xSlot[k][j]==0){ *v=g_xVal[k][j]; return 1; } return 0; }
static void inqFront(int k, u32 q){ float sv; if(!xSlot0(k,&sv)) return;   /* drivers only (the brain sends ctlx 0 to the rows it drives) */
  u32 sen=*(u32*)(q+4); if(!sen || IsBadReadPtr((void*)sen,8)) return; u32 nd=*(u32*)sen; if(!nd || nd==sen || IsBadWritePtr((void*)nd,0x20)) return;
  unsigned short *sh=(unsigned short*)(nd+8); float t=decQ(sh[3]), want=mvThr(k,g_extThr[k]), s0=decQ(sh[0]);
  g_inqThrN[k]++; g_inqThrSum[k]+=t; if(fabsf_(t)<0.05f) g_inqThrZ[k]++; if(fabsf_(t-want)>0.05f) g_inqThrMis[k]++; if(fabsf_(s0-sv)>0.05f) g_inqStrMis[k]++;
  if(g_inqFix){ sh[3]=(unsigned short)encQ(want); sh[0]=(unsigned short)encQ(sv); g_inqFixN++; } }
static void inqRows(void){ int sh=0; for(int k=0;k<g_nobj && sh<6;k++) if(g_inqThrN[k]){ puts_(" | drv "); int_(k); puts_(" n "); int_((int)g_inqThrN[k]); puts_(" thr0 "); int_((int)g_inqThrZ[k]);
    puts_(" thrOff "); int_((int)g_inqThrMis[k]); puts_(" strOff "); int_((int)g_inqStrMis[k]); puts_(" mean "); flt_(g_inqThrSum[k]/(float)g_inqThrN[k]); sh++; }
  for(int k=0;k<g_nobj;k++){ g_inqThrN[k]=g_inqThrZ[k]=g_inqThrMis[k]=g_inqStrMis[k]=0; g_inqThrSum[k]=0.0f; } }
/* v105h DRIVE PROBE (USER 2026-11-24: 'probe the DLL' for 'tanks ... turn in place and expose themselves, go back and forth ... struggle to navigate
   the terrain efficiently especially compared to players'). FACTS before it: [V replay 2026-11-23 Mimoyecques, scratchpad rep_vspeed / rep_vturn]
   bot top speeds now equal the human's (Sherman: bots p99 12.7 m/s, human max 11.0; the FH 'half speed' was before the s8t228 steer dead band);
   bot tanks turned in place 14-18 % of their driving time and took hard turns (> 15 deg/s) at a median 2.5 m/s; [V bf42brain.log] at throttle +1
   tanks averaged 6.2 m/s with steer 0 and 2.4 m/s with |steer| > 0.6 (a third of those samples). UNKNOWN: which steer values the human's keys give
   (+-1? scaled by Land.con setLandSeaKeyboardSensitivity 0.5?) and how a hull answers each steer size (yaw rate, speed lost).
   Here, once per server frame per player (onInQ, i.e. before 0x4B6A30 applies that frame's input), for the human and every brain-driven DRIVER row
   in position 0 (P->vt[0x38]() -> 0x406840 -> vt[0x2C]() == 0, as the seat code): the input about to be applied = the queue's front entry after the
   v104r rewrite (slot 0 steer / slot 3 throttle shorts, decQ; empty queue = zero input) and the root PCO's matrix (+0x74: fwd 8/10, pos 12/14) ->
   per frame speed and yaw rate, binned throttle F (> 0.1) / R (< -0.1) / 0 x |steer| 0 (< 0.05) / 1 (<= 0.35) / 2 (<= 0.7) / 3: seconds, mean speed,
   mean yaw rate, mean speed change per s; plus a |steer| histogram (0 / <=.2 / <=.4 / <=.6 / <=.8 / <=1 / >1). 'DRVPROBE H|B<row> <root template>'
   lines in BF42AI.log every 30 s for rows with >= 2 s sampled. Switch drvprobe 0|1 (default 1). */
#define DPH MAXOBJ
static u32 g_dpLogT;
static double g_dpT[MAXOBJ+1]; static float g_dpX[MAXOBJ+1], g_dpZ[MAXOBJ+1], g_dpH[MAXOBJ+1], g_dpV[MAXOBJ+1]; static u32 g_dpRoot[MAXOBJ+1], g_dpTpl[MAXOBJ+1];   /* template kept: the root may be destroyed before the log line */
static float g_dpS[MAXOBJ+1][3][4][4];   /* [row][thr F/R/0][steer bin][seconds, distance, |yaw| deg, speed change] */
static u32 g_dpHist[MAXOBJ+1][7];
static int dpDriverRoot(u32 P, u32 *rootOut){
  if(!P || IsBadReadPtr((void*)P,0x184) || *(u32*)P!=0x8C44B0u) return 0;
  u32 s=*(u32*)(P+0x64), b=*(u32*)(P+0x98); if(!s || s==b) return 0;
  u32 r=vehRoot(s); if(!r || IsBadReadPtr((void*)(r+0x74),64)) return 0;
  if(!callable(P,0x38)) return 0; u32 ctl=((Fn0)*(u32*)(*(u32*)P+0x38))((void*)P); if(!callable(ctl,0x8)) return 0;
  u32 cur=((Fn0)0x406840)((void*)ctl); if(!callable(cur,0x2C)) return 0;
  if(((Fn0)*(u32*)(*(u32*)cur+0x2C))((void*)cur)!=0) return 0;
  *rootOut=r; return 1; }
static void drvLog(void){ u32 t=GetTickCount(); if(t-g_dpLogT<30000u) return; g_dpLogT=t; int tp0=g_toPkt; g_toPkt=0;
  static const char *TB="FR0";
  for(int k=0;k<=MAXOBJ;k++){ float tot=0; for(int a=0;a<3;a++) for(int s=0;s<4;s++) tot+=g_dpS[k][a][s][0]; if(tot<2.0f) continue;
    char nm[40]; nm[0]=0; puts_("DRVPROBE "); if(k==DPH) puts_("H"); else { puts_("B"); int_(k); }
    puts_(" "); if(g_dpTpl[k] && tplName(g_dpTpl[k],nm,39)) puts_(nm); else puts_("-");
    puts_(" s "); flt_(tot);
    for(int a=0;a<3;a++) for(int s=0;s<4;s++){ float *q=g_dpS[k][a][s]; if(q[0]<0.3f) continue;
      puts_(" | "); { char cc[3]={TB[a],(char)('0'+s),0}; puts_(cc); } puts_(" s "); flt_(q[0]); puts_(" v "); flt_(q[1]/q[0]); puts_(" yr "); flt_(q[2]/q[0]); puts_(" acc "); flt_(q[3]/q[0]); }
    puts_(" | steerhist"); for(int h=0;h<7;h++){ puts_(" "); int_((int)g_dpHist[k][h]); }
    flush_();
    for(int a=0;a<3;a++) for(int s=0;s<4;s++) for(int z=0;z<4;z++) g_dpS[k][a][s][z]=0.0f; for(int h=0;h<7;h++) g_dpHist[k][h]=0; }
  g_toPkt=tp0; }
static void drvProbe(u32 P){
  int k=-1;
  if(P==g_humanP) k=DPH;
  else for(int j=0;j<g_inqN;j++) if(g_inqP[j]==P){ float sv; if(xSlot0(g_inqK[j],&sv)) k=g_inqK[j]; break; }
  if(k<0) return;
  u32 root=0; if(!dpDriverRoot(P,&root)){ g_dpRoot[k]=0; return; }
  float *m=(float*)(root+0x74); double now=*(double*)0x9A2160; float h=fatan2d(m[8],m[10]), x=m[12], z=m[14];
  float thr=0.0f, st=0.0f; u32 q=*(u32*)(P+0x180);
  if(q && !IsBadReadPtr((void*)q,0x2C) && *(u32*)(q+8)){ u32 sen=*(u32*)(q+4); u32 nd=(sen && !IsBadReadPtr((void*)sen,8))?*(u32*)sen:0;
    if(nd && nd!=sen && !IsBadReadPtr((void*)nd,0x20)){ unsigned short *sh=(unsigned short*)(nd+8); thr=decQ(sh[3]); st=decQ(sh[0]); } }
  if(g_dpRoot[k]!=root){ u32 tp=IsBadReadPtr((void*)(root+0x4C),4)?0:*(u32*)(root+0x4C);
    if(tp!=g_dpTpl[k]){ for(int a=0;a<3;a++) for(int s=0;s<4;s++) for(int z=0;z<4;z++) g_dpS[k][a][s][z]=0.0f; for(int h=0;h<7;h++) g_dpHist[k][h]=0; }   /* one template per line */
    g_dpRoot[k]=root; g_dpTpl[k]=tp; g_dpT[k]=now; g_dpX[k]=x; g_dpZ[k]=z; g_dpH[k]=h; g_dpV[k]=0.0f; return; }
  double dt=now-g_dpT[k];
  if(dt<0.004){ return; }
  if(dt>0.25){ g_dpT[k]=now; g_dpX[k]=x; g_dpZ[k]=z; g_dpH[k]=h; return; }
  float dx=x-g_dpX[k], dz=z-g_dpZ[k], v=fsqrt(dx*dx+dz*dz)/(float)dt, dh=h-g_dpH[k]; while(dh>180.0f) dh-=360.0f; while(dh<-180.0f) dh+=360.0f;
  int a=thr>0.1f?0:thr<-0.1f?1:2; float as=fabsf_(st); int sb=as<0.05f?0:as<=0.35f?1:as<=0.7f?2:3;
  float *acc=g_dpS[k][a][sb]; acc[0]+=(float)dt; acc[1]+=v*(float)dt; acc[2]+=fabsf_(dh); acc[3]+=v-g_dpV[k];
  g_dpHist[k][as<0.05f?0:as<=0.2f?1:as<=0.4f?2:as<=0.6f?3:as<=0.8f?4:as<=1.0f?5:6]++;
  g_dpT[k]=now; g_dpX[k]=x; g_dpZ[k]=z; g_dpH[k]=h; g_dpV[k]=v; }
static void inqMain(u32 P);
/* v107f GUNFEED (s8t500). FACTS [V 8 server rounds BF1918 Amiens / Broodseinde, scratchpad aitpl.py]: of 29 gun types the brain manned one never moved -
   FlyingPig: 14 crews, up to 12 min each, 10801 log lines with an aim order (lx / ly up to 2.5), barrel within 0.3 deg, no shot; it is the only one whose
   PlayerControlObject has no ObjectTemplate.aiTemplate line (the trench mortar beside it, same axes, has one and shoots). The game queues a bot's input only from
   the plan run of the vehicle's AI template (FLYFEED note above); all 8 rounds were on a dedicated server, where the queue fill is off (inqfill 0) - nothing
   ever reached that gun. (A first try looked for clear mask bits 4 / 5 only: [V server round 14:10] it never acted, 'INQ calls 0' = the bits were set.) A slot
   whose bit is clear is sent as 0 (0x483E70), so both are looked at. NOW: a seated row that is no driver, whose brain orders an aim or a shot while its queue is
   empty (or bits 4 and 5 are clear) for GUNFEED_N server frames running, gets bits 4 / 5 / 8 set for the rest of its stay in the seat; an empty queue is filled,
   an entry the game queued gets the row's aim and fire (slots 4 / 5 / 8). Rows the game feeds are untouched. Switch gunfeed 0|1 (default 1), 'gunfeed' in the
   INQ line, one line 'GUNFEED row k' per stay (first 300). */
#define GUNFEED_N 30
static int gunFeed(int k, u32 in, u32 w, u32 P, u32 q){ float sv; u32 m; const u32 look=(1u<<4)|(1u<<5); u32 B=g_perc[k];   /* the row is checked anew: g_inq* are up to 100 ms old, a reset round frees them */
  if(!g_gunFeed || in!=g_obj[k] || !B || IsBadReadPtr((void*)B,0xB8) || *(u32*)(B+4)!=in || *(u32*)(B+0xB4)!=w || IsBadReadPtr((void*)w,4) || *(u32*)w!=P || IsBadWritePtr((void*)in,0xE8)) return 0;
  if(g_gunStarve[k]<GUNFEED_N){
    m=*(u32*)(in+0xE0); if(((m&look) && *(u32*)(q+8)) || xSlot0(k,&sv)){ g_gunStarve[k]=0; return 0; }
    if(g_extLook[k]==0.0f && g_extLy[k]==0.0f && g_extFire[k]==0.0f) return 0;
    if(++g_gunStarve[k]<GUNFEED_N) return 0;
    if(!g_gunFeedLog[k] && g_gunFeedLogN<300){ g_gunFeedLog[k]=1; g_gunFeedLogN++; int tp0=g_toPkt; g_toPkt=0; puts_("GUNFEED row "); int_(k); puts_(": aim ordered for "); int_(GUNFEED_N);
      puts_(" frames, the game passes none on (queue "); int_((int)*(u32*)(q+8)); puts_(", look bits "); int_((int)((m&look)>>4)); puts_(": no AI template) - the DLL sends aim and fire, lx "); flt_(g_extLook[k]); puts_(" ly "); flt_(g_extLy[k]); puts_(" t "); int_((int)GetTickCount()); flush_(); g_toPkt=tp0; } }
  *(u32*)(in+0xE0)|=look|(1u<<8); return 1; }
static void gunFront(int k, u32 q, u32 in){   /* the entry the game queued: aim and fire of this row (inqFront does steer / throttle for drivers) */
  u32 sen=*(u32*)(q+4); if(!sen || IsBadReadPtr((void*)sen,8)) return; u32 nd=*(u32*)sen; if(!nd || nd==sen || IsBadWritePtr((void*)nd,0x20)) return;
  float *iv=(float*)in; unsigned short *sh=(unsigned short*)(nd+8); ctlWrite(k); sh[4]=(unsigned short)encQ(iv[4]); sh[5]=(unsigned short)encQ(iv[5]); sh[8]=(unsigned short)encQ(iv[8]); g_gunFeedN++; }
/* v107k FOOTFEED (s8t509, switch footfeed). FACTS [V 8 server rounds BF1918 Amiens w546-w554, brain logs]: in 4 of 8 rounds a man who had got up from a gun or a tank seat
   stood still to his death or the round's end (bot41 > 4 min beside a burning Frz155er, bot29 85 s, bot15 26 s); the brain drove him all the time ('STUCK bot41: moved 0.00 m
   ... slots Throttle=0.00', 'botrep 41 ext=1 kind=2 planCalls=0 skips=0'), the rays found nothing round him, the roster had him right (seat 0, dead 0). [V s8t362-s8t498 notes,
   brainlib/naval.py RELSTRAND]: the same signature on 6 of ~10 men released from ship posts on Wake / Iwo. An AI player's input is written (ctlWrite) and queued (0x7420D0)
   only when the game runs one of his plan actions; after some seat exits it runs none any more [why: U], so his input object stays at zero. NOW: a man on foot under the
   brain's control whose row had no plan call for FOOTFEED_MS, and that for FOOTFEED_MS more, gets his controls written and queued here once per server frame, as a human's.
   An entry of the game in his queue, a plan call, a seat or death ends it. Own step (not inqMain): it works with inqfill 0 = on a dedicated server too; every pointer is
   looked at anew when it writes (a reset round frees them). Line 'FOOTFEED row k' per stay (first 200), count in the INQ line. */
static int g_footFeed=1; static u32 g_footFeedN, g_footFeedLogN, g_ffT[MAXOBJ], g_ffRef, g_ffP[16]; static int g_ffK[16], g_ffN; static u8 g_ffLog[MAXOBJ];
#define FOOTFEED_MS 2000u
static int footOwn(int k){ return g_isAI[k] && !g_bseat[k] && g_kind[k]==2 && extOn(k) && !isNative(k) && !deadRow(k) && !rowSeated(k) && !inqFlying(k); }
static void footRefresh(u32 t){ g_ffN=0;
  for(int k=0;k<g_nobj;k++){
    if(t-g_planT[k]<FOOTFEED_MS || !footOwn(k)){ g_ffT[k]=0; g_ffLog[k]=0; continue; }
    if(!g_ffT[k]) g_ffT[k]=t?t:1u;
    if(t-g_ffT[k]<FOOTFEED_MS || g_ffN>=16) continue;
    u32 P=g_rowP[k]; if(!P || IsBadReadPtr((void*)P,0x184) || *(u32*)P!=0x8C44B0u) continue;
    g_ffP[g_ffN]=P; g_ffK[g_ffN++]=k; } }
static void footMain(u32 P){ if(!g_footFeed) return;
  u32 t=GetTickCount(); if(t-g_ffRef>=250u){ g_ffRef=t; if(brainHolds()) footRefresh(t); else g_ffN=0; }
  for(int j=0;j<g_ffN;j++){ if(g_ffP[j]!=P) continue; int k=g_ffK[j];
    if(!g_ffT[k] || g_rowP[k]!=P || IsBadReadPtr((void*)P,0x184) || *(u32*)P!=0x8C44B0u || !footOwn(k)) return;
    u32 in=g_obj[k], B=g_perc[k]; if(!in || !B || IsBadReadPtr((void*)B,0xB8) || *(u32*)B!=0x936690u || *(u32*)(B+4)!=in || IsBadWritePtr((void*)in,0xE8)) return;
    u32 w=*(u32*)(B+0xB4); if(!w || IsBadReadPtr((void*)w,4) || *(u32*)w!=P) return;
    u32 q=*(u32*)(P+0x180); if(!q || IsBadReadPtr((void*)q,0x2C)) return;
    if(*(u32*)(q+8)){ g_ffT[k]=0; return; }   /* the game queued something for him: wait again */
    *(u32*)(in+0xE0)|=(1u<<0)|(1u<<3)|(1u<<4)|(1u<<5)|(1u<<8); ctlWrite(k); ((SendIn)0x7420D0u)((void*)w,(void*)in); g_footFeedN++;
    if(!g_ffLog[k] && g_footFeedLogN<200){ g_ffLog[k]=1; g_footFeedLogN++; int tp0=g_toPkt; g_toPkt=0; puts_("FOOTFEED row "); int_(k); puts_(": the game has run no plan for him for "); int_((int)((t-g_planT[k])/1000u));
      puts_(" s - the DLL queues his controls, thr "); flt_(((float*)in)[3]); puts_(" look "); flt_(((float*)in)[4]); puts_(" t "); int_((int)t); flush_(); g_toPkt=tp0; }
    return; } }
void onInQ(u32 P){ inqMain(P); footMain(P); if(g_dpOn){ drvProbe(P); drvLog(); } }
static void inqMain(u32 P){ if(!g_inqOn) return; g_inqCalls++;
  u32 t=GetTickCount(); if(t-g_inqT>=100u){ g_inqT=t; inqRefresh(); }
  for(int j=0;j<g_inqN;j++){ if(g_inqP[j]!=P) continue; int k=g_inqK[j];
    if(!extOn(k) || !g_bseat[k]) return;
    u32 q=*(u32*)(P+0x180); if(!q || IsBadReadPtr((void*)q,0x2C)){ g_inqFail++; return; }
    if(g_inqFly[j]){   /* v106w FLYFEED: a fly-mode row is left alone while the game queues its input */
      if(*(u32*)(q+8)){ g_inqStarve[k]=0; return; }
      if(g_inqStarve[k]<250) g_inqStarve[k]++;
      if(g_inqStarve[k]<FLYFEED_N) return;
      FLY *f=flyOf(k); u32 in_=g_inqIn[j]; if(!f || in_!=g_obj[k] || IsBadWritePtr((void*)in_,0xE8)){ g_inqFail++; return; }
      { float *iv=(float*)in_; *(u32*)(in_+0xE0)|=(1u<<0)|(1u<<1)|(1u<<2)|(1u<<3)|(1u<<8)|(1u<<23);
        iv[0]=f->out[0]; iv[1]=f->out[1]; iv[2]=f->out[2]; iv[3]=f->thr; iv[8]=f->fire; iv[23]=f->bomb; }
      ((SendIn)0x7420D0u)((void*)g_inqW[j],(void*)in_); g_flyFeedN++;
      if(!g_flyFeedLog[k] && g_flyFeedLogN<300){ g_flyFeedLog[k]=1; g_flyFeedLogN++; int tp0=g_toPkt; g_toPkt=0; puts_("FLYFEED row "); int_(k); puts_(" m"); int_(f->mode); puts_(" ph"); int_(f->phase);
        puts_(": input queue empty "); int_(FLYFEED_N); puts_(" frames running - the game queues no input for this vehicle (no AI template); the DLL queues the fly controls each frame, thr "); flt_(f->thr); puts_(" t "); int_((int)GetTickCount()); flush_(); g_toPkt=tp0; }
      return; }
    int gf_=gunFeed(k,g_inqIn[j],g_inqW[j],P,q); if(!g_inqOn && !gf_) return;   /* v107f (inqfill 0 = a dedicated server: only the starved guns) */
    if(*(u32*)(q+8)){ g_inqHad++; g_inqRowHad[k]++; inqFront(k,q); if(gf_) gunFront(k,q,g_inqIn[j]); return; }
    g_inqEmpty++; g_inqRowEmpty[k]++; if(gf_) g_gunFeedN++;
    u32 in=g_inqIn[j]; if(IsBadWritePtr((void*)in,0xE8)){ g_inqFail++; return; }
    ctlWrite(k); ((SendIn)0x7420D0u)((void*)g_inqW[j],(void*)in); g_inqPush++; if(*(u32*)(q+8)) inqFront(k,q); return; } }
__attribute__((naked)) void inqStub(void){ __asm__ volatile(   /* replaces 'call 0x4B6A30' at 0x4B6C75: thiscall ecx = manager, [esp+4] = P, [esp+8] = t */
  "pushal\n\t" "pushl 0x24(%esp)\n\t" "call _onInQ\n\t" "addl $4,%esp\n\t" "popal\n\t" "movl $0x4B6A30,%eax\n\t" "jmp *%eax\n\t"); }
static void inqLog(int force){ u32 t=GetTickCount(); if(!force && t-g_inqLogT<20000u) return; g_inqLogT=t;
  int tp0=g_toPkt; g_toPkt=0; puts_("INQ fill "); int_((int)g_inqOn); puts_(" calls "); int_((int)g_inqCalls); puts_(" rows "); int_(g_inqN);
  puts_(" queued "); int_((int)g_inqHad); puts_(" empty "); int_((int)g_inqEmpty); puts_(" pushed "); int_((int)g_inqPush); puts_(" fail "); int_((int)g_inqFail); puts_(" fix "); int_((int)g_inqFix); puts_(" rewritten "); int_((int)g_inqFixN); puts_(" | chute native "); int_((int)g_chuteNat); puts_(" blocked "); int_((int)g_chuteBlk); puts_(" | seat "); int_((int)g_seatN); puts_(" | flyfeed "); int_((int)g_flyFeedN); puts_(" gunfeed "); int_((int)g_gunFeedN); puts_(" footfeed "); int_((int)g_footFeedN); flush_(); g_toPkt=tp0; }
/* v103z REGISTRATION FACTS (USER 2026-11-05: 'we should address this so not a single frame of in game AI is needed'). FACT [V static]: the
   owner lookup B->vt[0xCC] = 0x7427D0 = 'mov eax,[ecx+0xA4]' (setter vt[0xD0] = 0x7427E0); AI code 0x745D48 / 0x745EA1 reset it to -1.
   s8t15: with every native plan action skipped, 0 rows registered. Logged now: REGFAIL (first 24 perception objects: which step fails -
   handle [B+0xA4], resolveHandle, realOf, soldierMat) + REGOK (plan calls seen before the lookup worked); PERCLINK (first 12 registered bots:
   where B and the input object are referenced from the player P, its body and the soldier, one pointer level deep) -> a direct P -> B link. */
static u32 g_rfX[128], g_rfN[128]; static int g_rfCnt, g_rfLog, g_rfOk, g_plLog;
static void regFail(u32 X, u32 h, u32 o, u32 r, int st){ int j; for(j=0;j<g_rfCnt;j++) if(g_rfX[j]==X) break;
  if(j==g_rfCnt){ if(g_rfCnt>=128) return; g_rfX[g_rfCnt]=X; g_rfN[g_rfCnt]=0; g_rfCnt++;
    if(g_rfLog<24){ g_rfLog++; int tp0=g_toPkt; g_toPkt=0; puts_("REGFAIL B "); hex_(X); puts_(" stage "); int_(st); puts_(" (1 handle 2 resolve 3 realOf 4 soldierMat) h "); hex_(h); puts_(" obj "); hex_(o); puts_(" real "); hex_(r); puts_(" t "); int_((int)GetTickCount()); flush_(); g_toPkt=tp0; } }
  g_rfN[j]++; if(st>=1 && st<=4) g_rfStage[st]++; }
static void regOk(u32 X){ for(int j=0;j<g_rfCnt;j++) if(g_rfX[j]==X){ if(g_rfOk<24){ g_rfOk++; int tp0=g_toPkt; g_toPkt=0; puts_("REGOK B "); hex_(X); puts_(" after "); int_((int)g_rfN[j]); puts_(" failed plan calls t "); int_((int)GetTickCount()); flush_(); g_toPkt=tp0; } return; } }
static void plFind(const char *nm, u32 base, u32 len, u32 X, u32 in, int deep){ if(!base || IsBadReadPtr((void*)base,len)) return;
  for(u32 o=0;o<len;o+=4){ u32 v=*(u32*)(base+o);
    if(v==X){ puts_(" B@"); puts_(nm); puts_("+"); hex_(o); } if(v==in){ puts_(" IN@"); puts_(nm); puts_("+"); hex_(o); }
    if(deep && v>=0x10000 && v!=X && v!=in && !IsBadReadPtr((void*)v,0x200)){ for(u32 o2=0;o2<0x200;o2+=4){ u32 w=*(u32*)(v+o2);
        if(w==X){ puts_(" B@["); puts_(nm); puts_("+"); hex_(o); puts_("]+"); hex_(o2); } if(w==in){ puts_(" IN@["); puts_(nm); puts_("+"); hex_(o); puts_("]+"); hex_(o2); } } } } }
static void permLink(u32 X, u32 in, u32 r){ if(g_plLog>=12) return; g_plLog++; int tp0=g_toPkt; g_toPkt=0;
  u32 bo=bodyOf(r); u32 P=(bo && !IsBadReadPtr((void*)(bo+0x418),4))?*(u32*)(bo+0x418):0;
  puts_("PERCLINK B "); hex_(X); puts_(" in "); hex_(in); puts_(" soldier "); hex_(r); puts_(" body "); hex_(bo); puts_(" P "); hex_(P);
  if(P && !IsBadReadPtr((void*)P,0xC8) && *(u32*)P==0x8C44B0u){ puts_(" id "); int_(*(int*)(P+0x70)); plFind("P",P,0x400,X,in,1); }
  plFind("body",bo,0x600,X,in,0); plFind("sol",r,0x200,X,in,1); flush_(); g_toPkt=tp0; }
static int deadRow(int k){ u32 P=g_rowP[k]; if(!P || IsBadReadPtr((void*)P,0xC8) || *(u32*)P!=0x8C44B0u) return 0;
  u32 bo=*(u32*)(P+0x98); if(!bo) return 1; if(IsBadReadPtr((void*)bo,0x270) || *(u32*)bo!=0x8EB128u) return 1; return *(u8*)(bo+0x26D)!=0; }
/* v105b: the soldier r of a plan call whose soldierMat failed (REGFAIL stage 4) -> 1 when its AI player sits in a seat: body / player / seat.
   [V BF42AI.log 2026-11-22 Mimoyecques]: 6 AI spawned seated in the C47 (SPAWNHOOK 'seated 1'), REGFAIL stage 4 right after, census 3 UNREG
   'seated 1', census 4 EJECT x6 ('C47' / 'C47Browning_PCO1' / 'C47_Passenger_PCO1..4' exited). [V v103g]: a soldier seated natively has
   [soldier+0x3C] = the seat object, its body = the seat's child (list [o+0xF0], next [+0x54], vt 0x8EB128) whose player controls that seat. */
#define SEATED_SOLDIER_VT 0x936D60u   /* v105c [V BF42AI.log 2026-11-22 03:03 SEATREGNO x2]: the soldier of an AI spawned in a C47 passenger seat has
   vt 0x936D60 (not 0x936BA0) and [+0x3C] = its seat PCO (vt 0x8F8670, = census 'seat' of that player) */
static int seatedSoldier(u32 r, u32 *pb, u32 *pP, u32 *ps){
  if(!r || IsBadReadPtr((void*)r,0x40) || (*(u32*)r!=g_soldierVt && *(u32*)r!=SEATED_SOLDIER_VT)) return 0;
  u32 c=*(u32*)(r+0x3C); if(!c || IsBadReadPtr((void*)c,4)) return 0;
  if(*(u32*)c==0x8EB128u){ if(IsBadReadPtr((void*)c,0x420)) return 0; u32 P=*(u32*)(c+0x418);
    if(!P || IsBadReadPtr((void*)P,0xB0) || *(u32*)P!=0x8C44B0u || *(u8*)(P+0xA8)==0 || *(u32*)(P+0x64)==*(u32*)(P+0x98)) return 0;
    *pb=c; *pP=P; *ps=*(u32*)(P+0x64); return 1; }
  if(IsBadReadPtr((void*)c,0xF8)) return 0;
  u32 ch=*(u32*)(c+0xF0); int g=0;
  while(ch && g<64 && !IsBadReadPtr((void*)ch,0x41C)){ if(*(u32*)ch==0x8EB128u){ u32 P=*(u32*)(ch+0x418);
      if(P && !IsBadReadPtr((void*)P,0xB0) && *(u32*)P==0x8C44B0u && *(u8*)(P+0xA8)!=0 && *(u32*)(P+0x64)==c){ *pb=ch; *pP=P; *ps=c; return 1; } }
    ch=*(u32*)(ch+0x54); g++; }
  if(*(u32*)c==0x8F8670u){ *ps=c; return 2; }   /* v105c: seated in a PCO whose body is not its child - the census links the body (SEATLINK) */
  return 0; }
u32 onPlan(void){ g_pCalls++; u32 X=g_pA2, A=g_pA1; int k=-1;
  tally(g_pRa,g_pRaN,8,g_pRet);
  if(X && !IsBadReadPtr((void*)X,8)){ tally(g_pXv,g_pXvN,8,*(u32*)X); k=idxOf(*(u32*)(X+4)); if(k>=0){ g_pM1++; g_bCalls[k]++; g_planT[k]=GetTickCount(); } }
  /* v95 (v93a/v94a: 'dpose bad' 82-98% on the first brain run after a game start, 0% on a later run - g_perc was linked ONLY in onCond = the native
     perception conditions, which do not run for bots whose plans the brain skips; planrep v94: Xvt 0x936690 in 10620/10620 calls, X+4 = a known
     bot input in all = X IS the perception object B) -> link it here, every AI tick, for every bot. */
  if(k>=0 && *(u32*)X==0x936690u && g_perc[k]!=X){ g_perc[k]=X; g_pLink++; }
  /* v103j (USER 2026-11-03 'fix this undetected AI problem'; s7t50 ROSTER FACT: 'Frederik Gruber' (id 210) walked from (541,337) to (550,645) over
     censuses 1-10 (100 s) and 'Wilhelm Pelzer' (id 206) for 50 s with NO row, driven by the native AI; id 215 sat in a Pak40 the whole round (3
     ejects, re-seated each time). Rows were made only by setInput calls from AI code, the infantry-control hook (0 rows) or the perception
     conditions (0 rows) - none of which ran for them. This hook runs for EVERY native AI plan action, X = the bot's perception object (v95 planrep:
     vt 0x936690 in 10620/10620 calls, X+4 = the input object) -> an unknown input object here = an AI bot the DLL does not know: register it now
     (owner soldier = realOf(resolveHandle(X->vt[0xCC](X))), the relinkAll / onCond lookup; soldier type checked, never the human). */
  if(k<0 && X && *(u32*)X==0x936690u && g_nobj<MAXOBJ && !IsBadReadPtr((void*)X,0x238)){ u32 in=*(u32*)(X+4), vt=*(u32*)X;
    if(in>=0x10000 && !IsBadReadPtr((void*)in,0xE8) && !IsBadReadPtr((void*)(vt+0xCC),4) && inText(*(u32*)(vt+0xCC))){
      u32 h_=((Fn0)*(u32*)(vt+0xCC))((void*)X), o_=resolveHandle(h_); u32 r=realOf(o_);   /* v103z: steps split for REGFAIL */
      if(!r || !soldierMat(r)) regFail(X,h_,o_,r, (!h_ || h_==0xFFFFFFFFu) ? 1 : !o_ ? 2 : !r ? 3 : 4); else regOk(X);
      int dup_=0; if(r) for(int j=0;j<g_nobj;j++) if(g_aiSoldier[j]==r){ dup_=1;   /* a soldier already on a row is not registered twice: */
          if(g_obj[j]!=in && g_isAI[j]){ static int npd; u32 o_=g_obj[j]; g_obj[j]=in; g_perc[j]=X; g_planReg++;   /* its row's input object is not this one -> the row follows the live one */
            if(npd++<40){ int tp0=g_toPkt; g_toPkt=0; puts_("PLANDUP row "); int_(j); puts_(" soldier "); hex_(r); puts_(" input "); hex_(o_); puts_(" -> "); hex_(in); flush_(); g_toPkt=tp0; } k=j; }
          break; }
      /* v106v ROWKEEP (s8t478, USER 2026-12-19 23:44 FH Alpenfestung: 'a b25 ... just sitting off the runway not moving'. FACTS [V BF42AI.log 375 / 966 /
         1284-1285 / 1386, bf42brain.log 23:46:01-23:49:25]: row 29 (id 225) registered with input 0x210AFB20; PLANDUP moved the row to the game's
         second input 0x210BA920 (same soldier); id 225's next life (SPAWNHOOK at the B26) came back on 0x210AFB20 - an input no row held and a soldier
         no row held -> 'NEW obj ... row 62': ONE player, TWO brain rows (row 61 the same for row 11). Both rows flew the B26 ('crew [bot29:drv,
         bot62:drv]'): row 29's sorties failed ('no ready in 45 s - DLL phase 0') and its exit E threw the real pilot out every ~50 s - 3 sorties, no
         take-off, parked off the runway at (970,343). A row is ONE player for the whole game (v106s): an unknown input whose soldier's player
         (body+0x418, or the seat's player for a seated spawn) is already an AI row's player -> that row follows the live input / perception (the
         relink pass then links its soldier with its usual guards); no new row. Switch rowkeep (default 1; 0 = v106u). */
      int kr_=-1;
      if(g_rowKeep && r && !dup_ && r!=g_player){ u32 P_=0;
        if(soldierMat(r)){ u32 bo_=bodyOf(r); if(bo_ && !IsBadReadPtr((void*)(bo_+0x418),4)) P_=*(u32*)(bo_+0x418); }
        else { u32 sb2_=0, sP2_=0, ss2_=0; if(seatedSoldier(r,&sb2_,&sP2_,&ss2_)==1) P_=sP2_; }
        if(plOk(P_) && *(u8*)(P_+0xA8)!=0) for(int j=0;j<g_nobj;j++) if(g_isAI[j] && g_rowP[j]==P_){ kr_=j; break; } }
      if(kr_>=0){ u32 oi_=g_obj[kr_]; g_obj[kr_]=in; g_perc[kr_]=X; g_planReg++; g_rowKeepN++;
        if(g_rowKeepLog<60){ int tp0=g_toPkt; g_toPkt=0; g_rowKeepLog++; puts_("ROWKEEP row "); int_(kr_); puts_(" id "); int_(*(int*)(g_rowP[kr_]+0x70)); puts_(" input "); hex_(oi_); puts_(" -> "); hex_(in);
          puts_(" soldier "); hex_(g_aiSoldier[kr_]); puts_(" / new "); hex_(r); puts_(" - its player has this row: no new row #"); int_((int)g_rowKeepN); flush_(); g_toPkt=tp0; }
        k=kr_; }
      else if(r && !dup_ && r!=g_player && soldierMat(r)){ int n_=g_nobj++; g_obj[n_]=in; g_isAI[n_]=1; g_perc[n_]=X; g_aiSoldier[n_]=r; if(!g_kind[n_]) g_kind[n_]=2; g_planReg++;
        if(g_planReg<=80){ int tp0=g_toPkt; g_toPkt=0; puts_("NEW obj="); hex_(in); puts_(" src=AI (plan) row "); int_(n_); puts_(" perc "); hex_(X); puts_(" soldier "); hex_(r); flush_(); g_toPkt=tp0; }
        permLink(X,in,r);   /* v103z */
        k=n_; }
      else if(r && !dup_ && r!=g_player && !soldierMat(r)){ u32 sb_=0, sP_=0, ss_=0;   /* v105b SEATREG: spawned SEATED -> a brain row in that seat (was: census EJECT) */
        int dupP_=0, sr_=seatedSoldier(r,&sb_,&sP_,&ss_); if(sr_==1) for(int j=0;j<g_nobj;j++) if(g_isAI[j] && (g_rowP[j]==sP_ || (g_seatReg[j] && g_seatRegBody[j]==sb_))){ dupP_=1; break; }
        if(sr_==2){ int n_=g_nobj++; g_obj[n_]=in; g_isAI[n_]=1; g_perc[n_]=X; g_aiSoldier[n_]=r; g_kind[n_]=2; g_seatReg[n_]=1; g_seatRegBody[n_]=0; g_planReg++; g_seatRegN++;   /* v105c: body linked by the census */
          if(g_seatRegN<=120){ int tp0=g_toPkt; g_toPkt=0; char nm[40]; nm[0]=0; if(!IsBadReadPtr((void*)(ss_+0x4C),4)) tplName(*(u32*)(ss_+0x4C),nm,39);
            puts_("SEATREG row "); int_(n_); puts_(" seat "); hex_(ss_); puts_(" '"); puts_(nm); puts_("' soldier "); hex_(r); puts_(" vt "); hex_(*(u32*)r); puts_(" input "); hex_(in); puts_(" body pending (census SEATLINK)"); flush_(); g_toPkt=tp0; }
          k=n_; }
        else if(sb_ && !dupP_){ int n_=g_nobj++; g_obj[n_]=in; g_isAI[n_]=1; g_perc[n_]=X; g_aiSoldier[n_]=r; g_kind[n_]=2; g_bseat[n_]=1; g_bseatBody[n_]=sb_; g_rowP[n_]=sP_;
          g_seatReg[n_]=1; g_seatRegBody[n_]=sb_; g_planReg++; g_seatRegN++;
          if(g_seatRegN<=120){ int tp0=g_toPkt; g_toPkt=0; char nm[40]; nm[0]=0; if(!IsBadReadPtr((void*)(ss_+0x4C),4)) tplName(*(u32*)(ss_+0x4C),nm,39);
            puts_("SEATREG row "); int_(n_); puts_(" id "); int_(*(int*)(sP_+0x70)); puts_(" team "); int_(*(int*)(sP_+0xAC)); puts_(" seat "); hex_(ss_); puts_(" '"); puts_(nm); puts_("' soldier "); hex_(r);
            puts_(" body "); hex_(sb_); puts_(" input "); hex_(in); puts_(" mat "); int_(seatRegMat(n_)!=0); flush_(); g_toPkt=tp0; }
          k=n_; }
        else if(!sb_ && sr_!=2 && g_seatRegFail++<24){ int tp0=g_toPkt; g_toPkt=0; u32 c_=(!IsBadReadPtr((void*)(r+0x3C),4))?*(u32*)(r+0x3C):0;
          puts_("SEATREGNO soldier "); hex_(r); puts_(" vt "); hex_(IsBadReadPtr((void*)r,4)?0:*(u32*)r); puts_(" [+0x3C] "); hex_(c_); puts_(" vt "); hex_((c_ && !IsBadReadPtr((void*)c_,4))?*(u32*)c_:0); flush_(); g_toPkt=tp0; } } } }
  if(A && !IsBadReadPtr((void*)(A+0x38),4)){ u32 b=*(u32*)(A+0x38); if(b && !IsBadReadPtr((void*)(b+4),4) && idxOf(*(u32*)(b+4))>=0) g_pM2++; }
  if(A && callable(A,0xC)) tally(g_pTy,g_pTyN,24,((Fn0)*(u32*)(*(u32*)A+0xC))((void*)A));
  /* v103w ROOT CAUSE of 'AI spawn in the water' (s8t13 SPAWNHOOK / SPAWNTRACE / SPAWNWATCH [V]): the game spawns AI on the deck like players (id 254
     at y 35.0 on the Shokaku); then the soldier SANK straight down through the deck at ~34 m/s to the water (19.6) in 0.6 s, written via a chain
     from the native plan interpreter (0x78C442 > 0x7841DC > 0x7A4E76) - native AI movement keeps the soldier at a ground height that ignores
     ship decks. Only the round-start wave sank (ids 254, 228): the brain connects ~7 s after it, and this skip needs g_nplan (sent by the brain);
     respawns after that (ids 205, 199) were skipped and stayed on deck. Now, after an autobrain launch and until the brain's 'nplan' command
     (sent ~4 s after its start; max 60 s), every AI plan action is skipped too (mode 1) - the soldier stands, physics keeps it on the deck. */
  int pre_=(!g_nplanSet && g_brainStartT && GetTickCount()-g_brainStartT<60000u);   /* until the brain says how plans are handled (its 'nplan', ~4 s) */
  /* v105v (server developer: Coral Sea spawns every bot straight into a plane / gun, setAIEnterOnSpawn 1 - this skip broke the game AI's plans there,
     75 events against 421): it is for soldiers ON FOOT on decks, so a seated row (its player controls an object other than his body) keeps its plan;
     off with HANDBACK / native (the game's AI plays from the start then) */
  if(pre_ && (g_handbackMs || g_nativeAll || rowSeated(k))){ pre_=0; if(k>=0) g_preSeatPass++; }
  if(pre_ && k>=0 && g_isAI[k] && !IsBadWritePtr((void*)g_pA3,1) && !IsBadWritePtr((void*)g_pA4,1)){ g_pSkips++; g_bSkips[k]++; g_preSkip++; return 1u; }
  /* v103x: no game-AI handoffs - while the brain is alive (a command within 5 s) every plan action of a REGISTERED AI row is skipped, any kind
     (was: own + kind 2 infantry, or a live ctl; s8t14 seated crews ran native). v103y (s8t15 FACT: skipping row-less AI too -> AIREG ai=0, census
     'registered 0 unreg 63', no NEW line, not one bot moved - the registration above needs the native plan to run for that bot first [V];
     v103v run: 62 rows from this hook): a row-less AI runs its plan actions (counted NOROW) until it is registered; its AI-code input writes
     stay zeroed (setInput hook), so it cannot move meanwhile. Brain gone 5 s (its 600 s self-stop) = native again. */
  /* v103zd RESPAWN DIAGNOSTIC (USER 2026-11-05: 63 AI but 57 alive - s8t19 FACT: each AI spawned exactly once, 6 died, none respawned; the brain
     will own respawns, but first the cause): a DEAD row (its player has no live body) runs its native plan actions - no body to move - so the
     spawn log shows which native code respawns AI (DEADRUN count). */
  /* v103ze: removed - s8t20 FACT: DEADRUN 0 (dead rows get no plan calls at all); the respawn gate is the game logic (RESPAWN lines) */
  if(brainHolds() && k>=0 && g_isAI[k] && !isNative(k) && !(!g_nplanSet && rowSeated(k)) && !IsBadWritePtr((void*)g_pA3,1) && !IsBadWritePtr((void*)g_pA4,1)){   /* v104a: native team runs its plan; v105v brainHolds; review: a seated row keeps its plan until the brain's 'nplan' too */
    g_pSkips++; g_bSkips[k]++; ctlWrite(k); return (u32)(g_nplan ? g_nplan : 1); }
  /* v103za: the soldier vtable is preset, so registration above no longer needs a native action -> a row-less AI's plan action is skipped too
     while the brain is alive (NOROW now counts SKIPPED actions of AI the lookup could not register yet: soldier not spawned / no matrix). */
  if(k<0 && brainHolds() && !IsBadWritePtr((void*)g_pA3,1) && !IsBadWritePtr((void*)g_pA4,1)){ g_pSkipU++; return (u32)(g_nplan ? g_nplan : 1); }
  return 0; }
__attribute__((naked)) void planStub(void){ __asm__ volatile(
  "movl %ecx,_g_pThis\n\t" "movl (%esp),%eax\n\t" "movl %eax,_g_pRet\n\t" "movl 4(%esp),%eax\n\t" "movl %eax,_g_pA1\n\t"
  "movl 8(%esp),%eax\n\t" "movl %eax,_g_pA2\n\t" "movl 12(%esp),%eax\n\t" "movl %eax,_g_pA3\n\t" "movl 16(%esp),%eax\n\t" "movl %eax,_g_pA4\n\t"
  "pushal\n\t" "call _onPlan\n\t" "movl %eax,_g_pSkip\n\t" "popal\n\t"
  "cmpl $1,_g_pSkip\n\t" "je 1f\n\t" "cmpl $2,_g_pSkip\n\t" "je 2f\n\t"
  "pushl %ecx\n\t" "movl 0xA78680,%eax\n\t" "jmp *_g_retP\n\t"
  "1:\n\t" "movl _g_pA4,%eax\n\t" "movb $0,(%eax)\n\t" "movl _g_pA3,%eax\n\t" "movb $1,(%eax)\n\t" "movb $1,%al\n\t" "ret $0x10\n\t"
  "2:\n\t" "movl _g_pA4,%eax\n\t" "movb $1,(%eax)\n\t" "movl _g_pA3,%eax\n\t" "movb $0,(%eax)\n\t" "xorl %eax,%eax\n\t" "ret $0x10\n\t"); }
/* v105i NATIVE CHUTE BLOCK (USER 2026-11-24 quick test: 'the bots were still deploying their parachutes at high altitude'). FACTS: [V bf42brain.log
   11:05:02-08] bots 8 / 11 / 17 / 20 left the C47 at h 83 m and fell 60 m in 6.3 s (9.5 m/s = under a chute) before the brain's '9' at 23 m
   (v59z178 para_step); [V static BF1942.exe] the native AI routine 0x7440E0.. (esi = the AI brain object, [esi+4] = its input object): when
   the controlled object's flag [obj+4] bit 22 is set and [0xA89FB8]->vt[0x9C](obj->vt[0x18]()) > 5.0 ([0x8D646C]), 0x74414C writes slot 22
   (MenuSelect9 = key 9 = the parachute item) = 1.0 STRAIGHT INTO the input object (mask bit 22 tested first) - not through setInput, so the
   v40 native MenuSelect block never saw it; else 0x744169 writes 0. Patch: 0x74414C (7 bytes 'mov dword [ecx+0x58], 0x3F800000') -> chuteStub:
   a row the brain marked ('chute i 1': its para_step opens the chute 18-23 m up) with its ctl live (extOn) gets slot 22 = 0; every other bot
   the game's 1.0 (unplanned falls, brain gone). Counts 'chute native N blocked M' in the INQ line and the 'chute' reply. */
void onChute(u32 in){ int k=idxOf(in);
  if(k>=0 && g_chuteMine[k] && g_isAI[k] && extOn(k)){ *(float*)(in+0x58)=0.0f; g_chuteBlk++; return; }
  if(k>=0 && g_isAI[k] && (int)(g_ejairUntil-GetTickCount())>0){ float *m=ownerMat(k);   /* v105j: just ejected by the brain's ejair -> its PARAFALL / para_step opens it */
    if(m && !IsBadReadPtr(m,64)){ float dx=m[12]-g_ejairPos[0], dz=m[14]-g_ejairPos[2]; if(dx*dx+dz*dz<EJAIR_R*EJAIR_R){ *(float*)(in+0x58)=0.0f; g_ejairHeld++; return; } } }
  *(float*)(in+0x58)=1.0f; g_chuteNat++; }
__attribute__((naked)) void chuteStub(void){ __asm__ volatile(   /* replaces 0x74414C 'mov dword [ecx+0x58], 0x3F800000'; then the routine's own jmp target 0x74416C */
  "pushal\n\t" "pushl %ecx\n\t" "call _onChute\n\t" "addl $4,%esp\n\t" "popal\n\t" "pushl $0x74416C\n\t" "ret\n\t"); }
static int patch(u32 at,const u8 *orig,int n,void *stub){ u8 *p=(u8*)at;
  for(int i=0;i<n;i++) if(p[i]!=orig[i]){ puts_("ABORT: unexpected bytes at "); hex_(at); flush_(); return 0; }
  u32 old; if(!VirtualProtect(p,n,0x40,&old)) return 0;
  p[0]=0xE9; *(u32*)(p+1)=(u32)stub-(at+5); for(int i=5;i<n;i++) p[i]=0x90; VirtualProtect(p,n,old,&old); return 1; }
/* v104c AI-INTERFACE NULL GUARDS (USER 2026-11-10 Midway co-op with subs: the game crashed, BF42AI.log 'CRASH? AV eip=00742EBB rw=00000000
   addr=00000000', ~70 s after two bots took the Gato / Sub7C). FACTS [V static BF1942.exe]: 0x742050 = [[wrapper]]->vt[0x38]() (the player's
   controlled object) ->vt[0x24](iface [0x927A04] = 9990001) = the AI interface of the object the AI player controls; 5 of its 7 callers test the
   result for 0 (0x71D9F7, 0x745D2B, 0x747663, 0x7992FC ...), two do not: 0x742EB9 (perception B vt slot 0x184 = 0x742E90, for an object of the
   own team: [eax] read -> the crash) and 0x72DE2B (B name/type query: [eax] read). [V Objects.rfa]: Gato and Sub7C have NO ObjectTemplate.aiTemplate
   (every AI-usable vehicle has one, e.g. FletcherAI) - an AI player seated in a sub controls an object with no AI interface [cause: strong
   evidence, not traced live]. Patches: 0x742EB9 (8b f8 8b 17 6a 16 8b cf) -> stub: edi = eax, 0 -> the function's own exit 0x742EF3, else the
   original 4 instructions -> 0x742EC1; 0x72DE03 (3b f8 5f 75 17) -> stub: the original compare / branch, plus 0 -> the 'same object' branch
   0x72DE08 (default name 0x934708). Counts in the CENSUS line (ainull a/b). */
__attribute__((naked)) void aiNullStubA(void){ __asm__ volatile(
  "movl %eax,%edi\n\t" "testl %edi,%edi\n\t" "jz 1f\n\t"
  "movl (%edi),%edx\n\t" "pushl $0x16\n\t" "movl %edi,%ecx\n\t" "pushl $0x742EC1\n\t" "ret\n\t"
  "1:\n\t" "incl _g_aiNullA\n\t" "pushl $0x742EF3\n\t" "ret\n\t"); }
__attribute__((naked)) void aiNullStubB(void){ __asm__ volatile(
  "cmpl %eax,%edi\n\t" "popl %edi\n\t" "je 1f\n\t" "testl %eax,%eax\n\t" "jz 2f\n\t" "pushl $0x72DE1F\n\t" "ret\n\t"
  "2:\n\t" "incl _g_aiNullB\n\t" "1:\n\t" "pushl $0x72DE08\n\t" "ret\n\t"); }
/* v106m FIRELISTENER (s8t436; USER 2026-12-13: 'on the very last round I played on Battle of Hue, I experienced a crash'). FACTS [V crash dump
   BF1942.exe.26924, 00:47:56, eip 0x947C45 = data; V static]: a fired weapon calls slot 0 of every listener in its list (+0x248 .. +0x24C, loop at 0x53DD15);
   listeners are added by 0x53C7F0 only, for the AI's weapon interface (0x7A4B70, listener vt 0x939F68, [listener+4] = the interface); its destructor
   (0x7A4B30) frees the listener without taking it off the weapon's list. A stock bot's weapons die with him; a bot that takes a dead man's kit
   (kitpick) fires a weapon that still lists the dead man's interface: the call goes into freed memory (bot46, first shot, 3 s after the pick-up).
   RULE: a listener is called only when it is readable, has that vtable and its interface is an object with a callable slot 0x84; else it is
   skipped (CENSUS lsnskip). */
u32 fireLsn(u32 o){ if(o && !IsBadReadPtr((void*)o,8) && *(u32*)o==0x939F68u && callable(*(u32*)(o+4),0x84)) return 1;
  g_lsnSkip++; if(g_lsnSkip<=20){ int tp0=g_toPkt; g_toPkt=0; puts_("LSNSKIP fired weapon's listener "); hex_(o); puts_(" is gone - not called (#"); int_((int)g_lsnSkip); puts_(")"); flush_(); g_toPkt=tp0; } return 0; }
__attribute__((naked)) void fireLsnStub(void){ __asm__ volatile(   /* 0x53DD15: mov ecx,[esi]; mov edx,[ecx]; call [edx] */
  "pushal\n\t" "pushl (%esi)\n\t" "call _fireLsn\n\t" "addl $4,%esp\n\t" "testl %eax,%eax\n\t" "popal\n\t" "jz 1f\n\t"
  "movl (%esi),%ecx\n\t" "movl (%ecx),%edx\n\t" "call *(%edx)\n\t" "1:\n\t" "pushl $0x53DD1B\n\t" "ret\n\t"); }
static void installV106m(void){ static const u8 l[6]={0x8B,0x0E,0x8B,0x11,0xFF,0x12};
  puts_("v106p GLIDE: helicopters (brain p2 & 128) glide down to the landing spot while braking (the human's quick landing)"); flush_();
  puts_("v106q HELIALT + HURRY2: a helicopter pilot's slot 23 weapon fires with the guns (fly av > 0, in arng); landings under fire sink faster"); flush_();
  puts_("v106r PYBUNDLE: autobrain starts BF42AI\\python\\python.exe (the bundled Python) before 'py -3' / 'python' when the switch names none that runs"); flush_();
  puts_("v106o HELIFLOW: helicopter speed ramps + damped pitch (brain p2 & 64), fly-through points (p2 & 32), quicker landings"); flush_();
  puts_("v106n LOCALHUMAN: only the game's local player counts as the host; everybody else who joins is a person row"); flush_();
  puts_("v106m FIRELISTENER patch: 0x53DD15 "); puts_(patch(0x53DD15,l,6,(void*)fireLsnStub)?"ok":"SKIPPED"); puts_(" (a weapon taken from a dead man no longer calls his AI)"); flush_();
  { u32 *ia=(u32*)0x8C3648, o2; if(inText(*ia)==0 && *ia && VirtualProtect(ia,4,0x04,&o2)){ g_peekO=(int (WINAPI *)(void*,void*,u32,u32,u32))*ia; *ia=(u32)peekHook; VirtualProtect(ia,4,o2,&o2); puts_("v106m FRAMES counter installed"); } else puts_("v106m FRAMES counter SKIPPED"); flush_(); }
  puts_("v106m CMDBATCH + DOGAIM: many commands per datagram; a pursuing plane's nose error is summed up, the bank takes the error below / above the nose (fly field dog)"); flush_(); }
static void installAiNull(void){ installV106m();
  static const u8 a[8]={0x8B,0xF8,0x8B,0x17,0x6A,0x16,0x8B,0xCF}, b[5]={0x3B,0xF8,0x5F,0x75,0x17};
  int ra=patch(0x742EB9,a,8,(void*)aiNullStubA); int rb=patch(0x72DE03,b,5,(void*)aiNullStubB);
  puts_("v104c AINULL patches: 0x742EB9 "); puts_(ra?"ok":"SKIPPED"); puts_(", 0x72DE03 "); puts_(rb?"ok":"SKIPPED"); puts_(" (an AI player's vehicle with no AI interface - subs - no longer crashes)"); flush_(); }
/* v104g LANDING-ZONE GUARD (USER 2026-11-15 Guadalcanal co-op with the destroyers added: 'Game crashed', BF42AI.log 'CRASH? AV eip=007416BE
   rw=00000000 addr=00000010', ~6 s after the first bots took the wheel of the destroyers' landing craft). FACTS [V static BF1942.exe]:
   0x7416B0 is a LANDING ZONE method called with this = 0 from the two landing-goal classes (vt 0x939AE0 slot 2 = 0x7A2A60, vt 0x939B20 slot 2
   = 0x7A2E20: ecx = [goal+0x1C]); [goal+0x1C] is the first constructor argument (0x7A2CC0 / 0x7A2D30) = the result of 0x73C730, which walks the
   strategic area's landing-zone list [area+0x170 .. +0x174] (AIStrategicArea.attachLandingZone, 0x73EA60) for the zone nearest to a position
   and returns 0 for an empty list - no caller tests it. The goals are only built when the unit's type bit is set in [area+0x17C]
   (AIStrategicArea.addLandingZoneUnit, setter 0x73C400): three inline tests in the order builder (0x73DEA8, 0x73E036, 0x73E209) and the
   getter 0x73C420 (3 callers). [V level files] Guadalcanal's AI/StrategicAreas.con keeps 'AIStrategicArea.addLandingZoneUnit LandingCraft'
   for two areas while every createLandingZone / attachLandingZone line is a rem - the developers' half-removed fleet; any level or mod with
   landing-zone units and no attached zone crashes the same way once an AI player sits in such a unit. Patches (4 x 'mov reg,[area+0x17C]',
   6 bytes each): the mask reads as 0 while the area's zone list is empty, so the game takes its own ordinary (non-landing) branch. Count in
   the CENSUS line (lzguard). NOT guarded [U]: the order builder's path through 0x73E381, which reads a local byte the function never
   writes ([esp+0xF]) when its area list is empty. */
__attribute__((naked)) void lzStubA(void){ __asm__ volatile(   /* 0x73DEA8: mov eax,[ebx+0x17C]; ecx is live (shift count) */
  "movl 0x17C(%ebx),%eax\n\t" "pushl %ecx\n\t" "movl 0x170(%ebx),%ecx\n\t" "cmpl 0x174(%ebx),%ecx\n\t" "popl %ecx\n\t" "jne 1f\n\t"
  "testl %eax,%eax\n\t" "jz 1f\n\t" "xorl %eax,%eax\n\t" "incl _g_lzGuard\n\t" "1:\n\t" "pushl $0x73DEAE\n\t" "ret\n\t"); }
__attribute__((naked)) void lzStubB(void){ __asm__ volatile(   /* 0x73E036: mov ebx,[edx+0x17C]; eax is free (mov eax,1 follows) */
  "movl 0x17C(%edx),%ebx\n\t" "movl 0x170(%edx),%eax\n\t" "cmpl 0x174(%edx),%eax\n\t" "jne 1f\n\t"
  "testl %ebx,%ebx\n\t" "jz 1f\n\t" "xorl %ebx,%ebx\n\t" "incl _g_lzGuard\n\t" "1:\n\t" "pushl $0x73E03C\n\t" "ret\n\t"); }
__attribute__((naked)) void lzStubC(void){ __asm__ volatile(   /* 0x73E209: mov ebx,[edx+0x17C]; eax is free (mov eax,1 follows) */
  "movl 0x17C(%edx),%ebx\n\t" "movl 0x170(%edx),%eax\n\t" "cmpl 0x174(%edx),%eax\n\t" "jne 1f\n\t"
  "testl %ebx,%ebx\n\t" "jz 1f\n\t" "xorl %ebx,%ebx\n\t" "incl _g_lzGuard\n\t" "1:\n\t" "pushl $0x73E20F\n\t" "ret\n\t"); }
__attribute__((naked)) void lzStubD(void){ __asm__ volatile(   /* 0x73C426 (getter 0x73C420): mov eax,[eax+0x17C]; edx is free (mov edx,1 follows) */
  "movl 0x170(%eax),%edx\n\t" "cmpl 0x174(%eax),%edx\n\t" "movl 0x17C(%eax),%eax\n\t" "jne 1f\n\t"
  "testl %eax,%eax\n\t" "jz 1f\n\t" "xorl %eax,%eax\n\t" "incl _g_lzGuard\n\t" "1:\n\t" "pushl $0x73C42C\n\t" "ret\n\t"); }
/* v107d NOARM GUARD (s8t496, server round 2026-12-21 22:46 FH Alpenfestung: the server ended at 22:55, log 'CRASH? AV eip=00622C1C rw=00000000
   addr=00000000' = 0x76372C of BF1942.exe, the same code). FACTS [V static BF1942.exe]: 0x762EA0 (slot of the vtables 0x937904 / 0x937C64) weighs the
   targets of an AI player against his OWN seat: [seat+0x30] unit, [+0x2C] mobile / physical, [+0x34] armament, [+0x38] control info. The drive part is
   tested for 0 at each of its five uses, the armament at neither of its two (0x763725, 0x763990). [V crash stack] mobile 0, armament 0, control info set
   = a PASSENGER seat (FH: 360 of 1063 seats with AI data have no Armament plug-in); rare, since the game normally does not weigh targets from one.
   Patch: no armament = this target is skipped (0x764360, the loop's own 'next target', reached by the test right before with the same stack and x87
   state). Only the path that crashed changes. Count in the CENSUS line (noarm). */
u32 g_noArm;
__attribute__((naked)) void noArmStub(void){ __asm__ volatile(   /* 0x76372C: mov edx,[ecx]; mov dword ptr [esp+0x38],0 (ecx = [esp+0x90], loaded by the line before) */
  "testl %ecx,%ecx\n\t" "jz 1f\n\t" "movl (%ecx),%edx\n\t" "movl $0,0x38(%esp)\n\t" "pushl $0x763736\n\t" "ret\n\t"
  "1:\n\t" "incl _g_noArm\n\t" "pushl $0x764360\n\t" "ret\n\t"); }
static void installNoArm(void){ static const u8 a[10]={0x8B,0x11,0xC7,0x44,0x24,0x38,0x00,0x00,0x00,0x00};
  puts_("v107d NOARM patch: 0x76372C "); puts_(patch(0x76372C,a,10,(void*)noArmStub)?"ok":"SKIPPED"); puts_(" (an AI player in a seat without weapon data no longer crashes the target choice)"); flush_(); }
/* v107e NOUNIT GUARD (s8t498, server round 2026-12-22 05:26 BF1918 Amiens: the server ended after 3.6 min, log 'CRASH? AV eip=0061A64B rw=00000000
   addr=00000024' = 0x75B07B of BF1942.exe, the same code). FACTS [V static BF1942.exe + crash dump]: 0x75AF40 plans the next step of an AI player whose
   order names a unit (a vehicle to get into): [order+4][player] = has one, [order+0xC][player] = its handle. The handle is looked up in the game's
   handle table (0xA786F0); a unit that is gone gives 0, and 0x75B074 tests 0 + 0x24 instead of 0. The function's own way out for 'this player has no
   unit' (0x75C185: end the running step, forget it, answer 0) stands at the same stack and does what the function does later on anyway.
   Patch: no unit = that way out. Only the path that crashed changes. Count in the CENSUS line (nounit). */
u32 g_noUnit;
__attribute__((naked)) void noUnitStub(void){ __asm__ volatile(   /* 0x75B074: lea eax,[esi+0x24]; test eax,eax (esi = the unit, edi = the AI player) */
  "testl %esi,%esi\n\t" "jz 1f\n\t" "leal 0x24(%esi),%eax\n\t" "testl %eax,%eax\n\t" "pushl $0x75B079\n\t" "ret\n\t"
  "1:\n\t" "incl _g_noUnit\n\t" "movl %edi,%ecx\n\t" "pushl $0x75C185\n\t" "ret\n\t"); }
static void installNoUnit(void){ static const u8 a[5]={0x8D,0x46,0x24,0x85,0xC0};
  puts_("v107e NOUNIT patch: 0x75B074 "); puts_(patch(0x75B074,a,5,(void*)noUnitStub)?"ok":"SKIPPED"); puts_(" (an AI player ordered into a vehicle that is gone no longer crashes)"); flush_(); }
static void installLzGuard(void){ installNoArm(); installNoUnit();
  static const u8 a[6]={0x8B,0x83,0x7C,0x01,0x00,0x00}, b[6]={0x8B,0x9A,0x7C,0x01,0x00,0x00}, d[6]={0x8B,0x80,0x7C,0x01,0x00,0x00};
  int ra=patch(0x73DEA8,a,6,(void*)lzStubA), rb=patch(0x73E036,b,6,(void*)lzStubB), rc=patch(0x73E209,b,6,(void*)lzStubC), rd=patch(0x73C426,d,6,(void*)lzStubD);
  puts_("v104g LZGUARD patches: 0x73DEA8 "); puts_(ra?"ok":"SKIPPED"); puts_(", 0x73E036 "); puts_(rb?"ok":"SKIPPED"); puts_(", 0x73E209 "); puts_(rc?"ok":"SKIPPED");
  puts_(", 0x73C426 "); puts_(rd?"ok":"SKIPPED"); puts_(" (a strategic area with landing-zone units and no landing zone no longer crashes)"); flush_(); }
/* v104i NO-AREA GUARDS (USER 2026-11-15 second Guadalcanal load, DLL v104h: 'Game crashed again as soon as the brain started';
   BF42AI.log 'CRASH? AV eip=00791A2B rw=00000000 addr=000000EC', all four LZGUARD patches ok, lzguard 0, ~3 s after the first spawns).
   FACTS [V static BF1942.exe]: 0x7918D0 = the strategic AI's 'which area is bot N in' update for a bot whose controlled object has
   [obj+0x10] bit 3; it calls 0x722C60(pos, type, unit, side) = the area with the highest value / distance^2 among the areas that admit
   the unit's vehicle group ([area+0xF0] bit, 0x740750), do not exclude its type ([area+0xF4], 0x7407C0) and are not landing-zone areas
   for it; 0 when none qualifies or every value is <= 0. Of its three callers 0x79279B tests for 0, the other two do not: 0x791A1B
   reads [area+0xEC] (this crash) and 0x79186C hands it to 0x791170, which reads [area+0xEC] too. [V level files] every strategic area of
   Guadalcanal's co-op is 'land' (the three sea areas are rem), ships are vehicle number 2 = group 'sea' - a bot at a ship's wheel has no
   area [cause: strong evidence - which bot it was is not in the log; CRASHREG now records registers and stack]. Patches: 0x791A20
   (8b f8 8b 46 5c) -> no area = the function's own 'area unchanged' exit 0x791A49; 0x791871 (56 50 8b 46 5c) -> no area = the call of
   0x791170 is skipped (the bot's record keeps area id -1, a state 0x7918D0 handles: its branch at 0x791932). Counts in CENSUS (areanull). */
__attribute__((naked)) void areaNullStubA(void){ __asm__ volatile(
  "movl %eax,%edi\n\t" "testl %edi,%edi\n\t" "jz 1f\n\t" "movl 0x5C(%esi),%eax\n\t" "pushl $0x791A25\n\t" "ret\n\t"
  "1:\n\t" "incl _g_areaNullA\n\t" "pushl $0x791A49\n\t" "ret\n\t"); }
__attribute__((naked)) void areaNullStubB(void){ __asm__ volatile(
  "testl %eax,%eax\n\t" "jz 1f\n\t" "pushl %esi\n\t" "pushl %eax\n\t" "movl 0x5C(%esi),%eax\n\t" "pushl $0x791876\n\t" "ret\n\t"
  "1:\n\t" "incl _g_areaNullB\n\t" "pushl $0x79187E\n\t" "ret\n\t"); }
static void installAreaNull(void){
  static const u8 a[5]={0x8B,0xF8,0x8B,0x46,0x5C}, b[5]={0x56,0x50,0x8B,0x46,0x5C};
  int ra=patch(0x791A20,a,5,(void*)areaNullStubA), rb=patch(0x791871,b,5,(void*)areaNullStubB);
  puts_("v104i AREANULL patches: 0x791A20 "); puts_(ra?"ok":"SKIPPED"); puts_(", 0x791871 "); puts_(rb?"ok":"SKIPPED"); puts_(" (a bot whose vehicle no strategic area admits no longer crashes)"); flush_(); }
static void installMove(void){
  static const u8 a[5]={0x83,0xEC,0x40,0x8B,0x02}, b[6]={0x81,0xEC,0xBC,0x00,0x00,0x00};
  static const u8 c[8]={0x83,0xEC,0x44,0xA1,0x80,0x86,0xA7,0x00};
  static const u8 dd[5]={0xA1,0x80,0x86,0xA7,0x00};
  if(patch(0x7B3930,dd,5,visStub) && patch(0x7B0D90,dd,5,lofStub)){ puts_("perception probes installed"); flush_(); }
  if(patch(0x7AE440,dd,5,weapStub)){ puts_("v53 weapon-ammo probe installed (0x7AE440)"); flush_(); }
  { static const u8 t9[9]={0x56,0x8B,0xF1,0x8B,0x0D,0x68,0xD7,0x97,0x00}; if(patch(0x5091C0,t9,9,tplStub)){ puts_("v56 template recorder installed (0x5091C0)"); flush_(); } }
  { static const u8 d8[8]={0xD8,0x4C,0x24,0x18,0x8B,0x54,0x24,0x44}; if(patch(0x4AEFB0,d8,8,dmgStub)){ puts_("v57 damage probe installed (0x4AEFB0)"); flush_(); } }
  { u32 *sl=(u32*)0x8D8EF0; u32 o2; if(*sl==0x4ADBA0u && VirtualProtect(sl,4,0x04,&o2)){ *sl=(u32)spawnHook; VirtualProtect(sl,4,o2,&o2); puts_("v103v spawn hook installed (GameLogic vt 0x148 -> 0x4ADBA0); v105p spawnresv -4 = the brain's own picks only (carrier pilots), others moved or held up to 120 s"); }
    else { puts_("v103v spawn hook SKIPPED: vt slot 0x8D8EF0 = "); hex_(*sl); } flush_(); }
  { u8 *cs=(u8*)0x4ADD23; u32 o2; if(cs[0]==0xE8 && *(int*)(cs+1)==(int)(0x485E20-0x4ADD28) && VirtualProtect(cs,5,0x40,&o2)){ *(int*)(cs+1)=(int)((u32)spPick-0x4ADD28u); VirtualProtect(cs,5,o2,&o2);
      puts_("v103zf SPAWNPICK patch installed (call 0x4ADD23 -> spPick)"); } else puts_("v103zf SPAWNPICK patch SKIPPED: bytes differ"); flush_(); }
  { u32 *sl=(u32*)0x8D8B4C; u32 o2; if(*sl==0x4B0C40u && VirtualProtect(sl,4,0x04,&o2)){ *sl=(u32)pendHook; VirtualProtect(sl,4,o2,&o2); puts_("v103zc PENDSPAWN hook installed (vt 0x8D8A68 slot 0xE4 -> 0x4B0C40)"); }
    else { puts_("v103zc PENDSPAWN hook SKIPPED: vt slot 0x8D8B4C = "); hex_(*sl); } flush_(); }
  { u32 *sl=(u32*)0x8D8E18; u32 o2; if(*sl==0x4AA490u && VirtualProtect(sl,4,0x04,&o2)){ *sl=(u32)gl70Hook; VirtualProtect(sl,4,o2,&o2); puts_("v103zb GL70 hook installed (GameLogic vt 0x70 -> 0x4AA490)"); }
    else { puts_("v103zb GL70 hook SKIPPED: vt slot 0x8D8E18 = "); hex_(*sl); } flush_(); }
  { static const u8 r7[7]={0x83,0xEC,0x20,0x8B,0x44,0x24,0x24}; if(patch(0x48A430,r7,7,radStub)){ puts_("v103zt radio recorder installed (0x48A430)"); flush_(); } }
  { static const u8 c7[7]={0xC7,0x41,0x58,0x00,0x00,0x80,0x3F}; if(*(u8*)0x744153==0xEB && *(u8*)0x744154==0x17 && patch(0x74414C,c7,7,chuteStub)){ puts_("v105i NATIVE CHUTE BLOCK installed (0x74414C -> chuteStub)"); }
    else puts_("v105i NATIVE CHUTE BLOCK SKIPPED: bytes at 0x74414C differ"); flush_(); }
  puts_("v105j AIR PASSENGERS: census keeps unregistered AI seated > 15 m up for the brain's 'ejair' (V row 'ua N'); v105k: no exit / seat change for a human player; v105l: spawnpref id -1 holds an AI respawn; v105m: unregistered AI seated in a beached landing craft ejected at the first census; v105n: a row that respawns INTO a seat (vt 0x936D60 soldier) is relinked to it (RELINKSEAT)"); flush_();
  puts_("v106f HELI: fly mode 6 = helicopter autopilot (lift-off, hover sign tests, fly / hold / land / attack; FLY 'heli ...' lines)"); flush_();
  puts_("v106g HELI2 + TAXI + LOGSHARE: helicopters point and go (banked turns, pitch = speed, gun runs), fly mode 7 = taxi on the ground, the log survives '+restart'"); flush_();
  puts_("v106h HELI3: helicopters clear the trees / buildings of the way ahead (brain top + distance), climb-limited speed, yaw rate, hover a hold within 35 m"); flush_();
  puts_("v106i TAXI2: taxi speed held on the signed speed with a leading throttle, spd < 0 = back up straight, p2 & 4 = brake and hold"); flush_();
  puts_("v106j HURRY: a helicopter landing with p2 & 8 (under fire) brakes harder, starts down sooner and sinks ~1.8x faster"); flush_();
  puts_("v107c SEATGUN: the state row names where the player's vehicle gun points"); flush_();
  puts_("v106l STRAFEAIM + FWDWPN: gun runs steer the nose onto a led aim point (fly mode 5, stk 1), rockets / cannons on the second trigger fire by their own lead; v106k NOSEAIM + GUNRUN + LANDIN: a pursuing plane steers its nose onto the aim point (fly mode 3, stk 1); helicopter gun runs lead the rockets and turn tight (mode 6, p2 & 16)"); flush_();
  { static const u8 i5[5]={0x83,0xEC,0x28,0x53,0x55}; if(patch(0x4AEB60,i5,5,impStub)){ puts_("v79 impact recorder installed (0x4AEB60)"); flush_(); } }
  { static const u8 r6[6]={0x8B,0x17,0x8D,0x44,0x24,0x24}; if(patch(0x53D584,r6,6,rndStub)){ puts_("v79 round recorder installed (0x53D584)"); flush_(); } }
  { static const u8 l6[6]={0x8B,0xF0,0x8D,0x7C,0x24,0x3C}; if(patch(0x53DA27,l6,6,lmStub)){ puts_("v87 launch-matrix source recorder installed (0x53DA27)"); flush_(); } }
  { static const u8 h9[9]={0x56,0x8B,0xF1,0x8A,0x86,0x2A,0x01,0x00,0x00}; if(patch(0x4BBF80,h9,9,hpStub)){ puts_("v74 health-change recorder installed (0x4BBF80)"); flush_(); } }
  if(patch(0x7B4FD0,dd,5,resetStub)){ puts_("reset hook installed"); flush_(); }
  { u8 *cs=(u8*)0x4B6C75; u32 o2; if(cs[0]==0xE8 && *(int*)(cs+1)==(int)(0x4B6A30-0x4B6C7A) && VirtualProtect(cs,5,0x40,&o2)){ *(int*)(cs+1)=(int)((u32)inqStub-0x4B6C7Au); VirtualProtect(cs,5,o2,&o2);
      puts_("v104r INPUT QUEUE FILL + FRONT REWRITE installed (call 0x4B6C75 -> inqStub); v105h DRIVE PROBE on it (DRVPROBE lines), 'seat' command"); } else puts_("v104q INPUT QUEUE FILL SKIPPED: bytes at 0x4B6C75 differ"); flush_(); }
  { u32 *vs=(u32*)(0x8EB128+0x98), old; if(*vs==0x4F8C40 && VirtualProtect(vs,4,0x40,&old)){ g_origEv=(EvFn)*vs; *vs=(u32)evHook; VirtualProtect(vs,4,old,&old);
      puts_("v72 shot recorder installed (vt 0x8EB128 slot 0x98)"); flush_(); } else { puts_("ABORT: shot recorder - unexpected vtable slot"); flush_(); } }
  { static const u8 e[6]={0x51,0xA1,0x80,0x86,0xA7,0x00}; if(patch(0x78C340,e,6,planStub)){ puts_("v51 plan-interpreter hook installed (0x78C340)"); flush_(); } }
  if(patch(0x7B59C0,a,5,moveStubA) && patch(0x7B5CD0,b,6,moveStubB) && patch(0x7B5420,c,8,moveStubC)){ puts_("tank + infantry hooks installed"); flush_(); } }
static void install(void){
  u8 *p=(u8*)SETINPUT; static const u8 orig[6]={0x81,0xEC,0xF8,0x00,0x00,0x00};
  for(int i=0;i<6;i++) if(p[i]!=orig[i]){ puts_("ABORT: bytes at 0x407DC0 differ from the analysed build; no hook installed"); flush_(); return; }
  u32 old; if(!VirtualProtect(p,6,0x40,&old)){ puts_("ABORT: VirtualProtect failed"); flush_(); return; }
  u32 rel=(u32)hookStub-(SETINPUT+5); p[0]=0xE9; *(u32*)(p+1)=rel; p[5]=0x90;
  VirtualProtect(p,6,old,&old);
  /* v103o (USER 2026-11-03: 'just have the AI spawn where the players spawn (on the ship) and then make them navigate to the ship stations,
     transport ships, and planes'). FACT [V static, BF1942.exe]: 'setAIEnterOnSpawn' command object (ctor 0x49F780, vtable 0x8DAC08) runs
     0x49F8D0: bl = [arg] (8A 18 at 0x49F8DA), then 0x5091C0(iface 0x949D = SpawnPoint) and mov [eax+0x20E], bl. Patched to xor bl, bl
     (32 DB): every SpawnPoint gets AIEnterOnSpawn 0 as the level loads (the DLL loads at game start, before any level) - every map / mod.
     [V Objects.rfa + Midway level]: only the ship SpawnPoints (Enterprise, Shokaku, Fletcher, Hatsuzuki, PrinceOW, Yamato, Gato, Sub7C) set it to 1;
     every land spawn point is 0 already. */
  { u8 *q=(u8*)0x49F8DA; if(q[0]==0x8A && q[1]==0x18 && *(u32*)0x49F8EE==0x020E9888u){ u32 o2; if(VirtualProtect(q,2,0x40,&o2)){ q[0]=0x32; q[1]=0xDB; VirtualProtect(q,2,o2,&o2);
        puts_("v103o AIENTER patch: setAIEnterOnSpawn forced 0 (0x49F8DA 8A18 -> 32DB) - AI spawn on deck like players"); } else puts_("v103o AIENTER patch: VirtualProtect failed"); }
    else { puts_("v103o AIENTER patch SKIPPED: bytes at 0x49F8DA differ from the analysed build"); } flush_(); }
  /* v103zr (USER 2026-11-06 Midway: the game crashed, BF42AI.log 'CRASH? AV eip=007972B5 rw=00000000 addr=00000020', in game code). [V static
     BF1942.exe] 0x797080 (called from 0x799AD0 <- 0x736DB4, inside the native 'BotManager::actionBegin' / 'SAI::updateEnd' update) walks a list,
     takes each entry object's handle (vt 0xCC: low 16 bits index, high 16 generation) and looks it up in the handle table [[0xA786F0]]; an empty
     or stale handle (deleted object) leaves eax = 0 at 0x7972B3 (xor eax,eax) and 0x7972B5 reads [eax+0x20] -> access violation. Patch:
     0x7972B3 33C0 -> EB58 = jmp 0x79730D, the loop's own 'skip this entry' (the je at 0x797280 goes there too; stack, ebp, esi and the x87
     stack are the same at both points). Only paths that crashed change. */
  { u8 *q=(u8*)0x7972B3; if(q[0]==0x33 && q[1]==0xC0 && q[2]==0x8B && q[3]==0x48 && q[4]==0x20){ u32 o2; if(VirtualProtect(q,2,0x40,&o2)){ q[0]=0xEB; q[1]=0x58; VirtualProtect(q,2,o2,&o2);
        puts_("v103zr STALEHANDLE patch: 0x7972B3 33C0 -> EB58 (an empty / stale handle skips the list entry instead of a NULL read)"); } else puts_("v103zr STALEHANDLE patch: VirtualProtect failed"); }
    else puts_("v103zr STALEHANDLE patch SKIPPED: bytes at 0x7972B3 differ from the analysed build"); flush_(); }
  installAiNull();   /* v104c */
  installLzGuard();  /* v104g */
  installAreaNull(); /* v104i */
  puts_("v104q hook installed at 0x407DC0. F6=freeze all F8=spin next bot F9=test modes F10=dump F11=trace F7=find player F5=auto cover OFF/ON (starts OFF) F4=ray test"); flush_();
}

#include "exesig.h"   /* v105a */
/* v105v HEARFIX (server developer, for_burd/hearfix.c: the game's own crash in ai::BotManager::actionHearing - Midway / Guadalcanal crashed ~8 s in
   whenever the game's AI ran them on their Linux server; it never showed here because v103x held the bots). The same code in this exe [V static
   BF1942.exe 0x797261-0x797317]: the loop over listening bots resolves each bot's equipment handle (BotMain vt 0xCC) in the handle table [0xA786F0];
   on a failed lookup (handle 0 at 0x797298 or a stale serial at 0x7972AD) it goes on at 0x7972B3 'xor eax,eax' and reads [0+0x20] -> crash (the
   found path enters at 0x7972B5). The 2 bytes at 0x7972B3 become 'jmp 0x79730D' = the loop's next-bot step (mov eax,[esp+0x10]; mov ebp,[ebp];
   cmp ebp,[eax+0x44]): nothing pushed, no FPU value live in between. Applied only when every byte of both places is as expected. Matters only
   when the game's own AI runs (handback / native / nativeteam). switches.txt 'hearfix = 0' = not applied. */
static int g_hearFix;
static void hearFix(void){ char hf[8]; if(swGet("hearfix",hf,8) && hf[0]=='0' && hf[1]==0){ puts_("v105v hearfix 0: the game's actionHearing null read is not repaired"); flush_(); return; }
  static const u8 site[14]={0x8B,0x01,0xEB,0x02,0x33,0xC0,0x8B,0x48,0x20,0x8B,0x01,0xFF,0x50,0x18}, nxt[10]={0x8B,0x44,0x24,0x10,0x8B,0x6D,0x00,0x3B,0x68,0x44};
  u8 *s=(u8*)0x7972AFu, *n=(u8*)0x79730Du; int ok=!IsBadReadPtr(s,14) && !IsBadReadPtr(n,10);
  for(int i=0;ok && i<14;i++) if(s[i]!=site[i]) ok=0;
  for(int i=0;ok && i<10;i++) if(n[i]!=nxt[i]) ok=0;
  u32 o; if(ok && VirtualProtect(s+4,2,0x40,&o)){ s[4]=0xEB; s[5]=(u8)(0x79730Du-(0x7972B3u+2u)); VirtualProtect(s+4,2,o,&o); g_hearFix=1; }
  puts_(g_hearFix?"v105v HEARFIX on: a listening bot whose equipment handle does not resolve is skipped (0x7972B3 -> 0x79730D), not read through 0":"v105v HEARFIX NOT applied (code not as expected)"); flush_(); }
BOOL WINAPI DllMain(void *h, u32 reason, void *r){
  (void)r;
  if(reason==1){
    char path[260]; u32 n=GetModuleFileNameA(h,path,250); while(n && path[n-1]!='\\') n--;
    for(u32 j=0;j<n && j<255;j++) g_dir[j]=path[j]; g_dir[n<255?n:255]=0;   /* v102k: the DLL's folder (autobrain) */
    const char *nm="BF42AI.log"; for(int i=0;nm[i];i++) path[n++]=nm[i]; path[n]=0;
    for(u32 j=0;j<=n && j<263;j++) g_logPath[j]=path[j]; g_logPath[263]=0; logOpen_(1); g_logTry=GetTickCount();   /* v106g LOGSHARE */
    /* v105a EXECHECK (USER 2026-11-20: 'make the DLL adapt to other versions' - e.g. exes with 4K-resolution tweaks): instead of one exact
       exe, accept any BF1942.exe whose section layout matches and whose bytes at every exe site the DLL + brain use (exesig.h, 144 sites,
       generated by installer/gen_exesig.py) are unchanged. Checked on the exe FILE, so other mods' run-time hooks cannot trip it. On a
       mismatch nothing is installed (no hooks, no brain): the game runs with its own AI instead of crashing. */
    { char exe[260]; unsigned fb=0; GetModuleFileNameA(0,exe,250); int r=exesigCheck(exe,&fb);
      if(r!=0){ puts_("v105a EXECHECK FAILED - BF42AI NOT LOADED, the game runs unmodified: ");
        if(r==-1) puts_("could not read BF1942.exe"); else if(r==-2){ puts_("section layout differs at "); hex_(fb); }
        else { puts_("bytes differ at "); hex_(fb); puts_(" ("); char t[12]; int n=0; u32 v=(u32)r; do{ t[n++]=(char)('0'+v%10); v/=10; }while(v);
          while(n) { char c[2]={t[--n],0}; puts_(c); } puts_(" exe sites of exesig.h differ)"); }
        flush_(); return 1; }
      }
    install();
    puts_("v105a EXECHECK: BF1942.exe compatible (section layout + all exe sites match)"); flush_();
    installMove();
    AddVectoredExceptionHandler(1,veh);
    { char kf[8]; if(swGet("keyfocus",kf,8)) g_keyFocus=(kf[0]!='0'); }   /* v105q */
    { char hr[8]; if(swGet("humanrows",hr,8)) g_humanRows=!(hr[0]=='0' && hr[1]==0); puts_(g_humanRows?"v105s humanrows 1: every other human player is a B row marked person (field 50); V rows list them as pc":"v105s humanrows 0: no person rows"); flush_(); }   /* s8t347 */
    { char lr[8]; if(swGet("lowrun",lr,8)) g_lowRun=!(lr[0]=='0' && lr[1]==0); puts_(g_lowRun?"v106s lowrun 1: a lined-up low plane starts a shallow gun run when it keeps 100 m of gun range before the break-off; no run starts banked over 60 deg":"v106s lowrun 0: gun runs start as v106r"); flush_(); }   /* s8t464 */
    { char lb[8]; if(swGet("lowbank",lb,8)) g_lowBank=!(lb[0]=='0' && lb[1]==0); puts_(g_lowBank?"v106t lowbank 1: below 150 m the gun-aim steering banks at most 60 deg (45 in a gun run) and never pulls upside down":"v106t lowbank 0: gun-aim banks up to 110 deg at any height (v106s)"); flush_(); }   /* s8t465 */
    { char ps[8]; if(swGet("pullsafe",ps,8)) g_pullSafe=!(ps[0]=='0' && ps[1]==0); puts_(g_pullSafe?"v106t pullsafe 1: a gun run breaks off by its sink rate (1 s of sink + the roll-out lost in the pull-out); no pull upside down in a pull-out":"v106t pullsafe 0: break-off height as v106s"); flush_(); }   /* s8t465 */
    { char rh[8]; if(swGet("recoilhold",rh,8)) g_recoilHold=!(rh[0]=='0' && rh[1]==0); puts_(g_recoilHold?"v106z recoilhold 1: soldiers hold a burst down by what their last rounds went high (RECOILHOLD)":"v106z recoilhold 0: soldier pitch aim as v106y"); flush_(); }   /* s8t490 */
    { char pc[8]; if(swGet("pullcurve",pc,8)) g_pullCurve=!(pc[0]=='0' && pc[1]==0); puts_(g_pullCurve?"v107a pullcurve 1: bomb and gun runs keep the height a pull-out needs at this angle and speed (PULLCURVE)":"v107a pullcurve 0: pull-out height as v106z"); flush_(); }   /* s8t491 */
    { char pa[8]; if(swGet("pullahead",pa,8)) g_pullAhead=!(pa[0]=='0' && pa[1]==0); puts_(g_pullAhead?"v106y pullahead 1: bomb and gun runs keep their pull-out room over the highest ground 1-2 s ahead and count a nose still pitching down (PULLAHEAD)":"v106y pullahead 0: pull-outs as v106x"); flush_(); }   /* s8t490 */
    { char ht[8]; if(swGet("hardturn",ht,8)) g_hardTurn=!(ht[0]=='0' && ht[1]==0); puts_(g_hardTurn?"v106x hardturn 1: a border turn (FLYTO with stk 2) pulls full elevator at the bank the plane can carry (HARDTURN)":"v106x hardturn 0: border turns as v106w"); flush_(); }   /* s8t490 */
    { char ff[8]; if(swGet("flyfeed",ff,8)) g_flyFeed=!(ff[0]=='0' && ff[1]==0); puts_(g_flyFeed?"v106w flyfeed 1: a row in a fly mode whose input queue stays empty (a vehicle with no AI template - FH Flettner) gets its fly controls queued every frame (FLYFEED)":"v106w flyfeed 0: fly-mode rows as v106v"); flush_(); }   /* s8t484 */
    { char rj[8]; if(swGet("rollfit",rj,8)) g_rollFit=!(rj[0]=='0' && rj[1]==0); puts_(g_rollFit?"v107h rollfit 1: the steering brakes a roll by what each plane type's ailerons were measured to do (ROLLFIT)":"v107h rollfit 0: roll damping as v107g"); flush_(); }   /* s8t508 */
    { char sa[8]; if(swGet("rollturn",sa,8)) g_rollTurn=!(sa[0]=='0' && sa[1]==0); puts_(g_rollTurn?"v107h rollturn 1: a bomb dive allows for the turn a plane's rolling makes (ROLLTURN)":"v107h rollturn 0: rolling is not allowed for"); }
    { char qr[8]; if(swGet("quickroll",qr,8)) g_quickRoll=!(qr[0]=='0' && qr[1]==0); puts_(g_quickRoll?"v107i quickroll 1: a plane whose turn trails its bank levels off quickly in a bomb dive (QUICKROLL)":"v107i quickroll 0: as before"); }
    { char fo[8]; if(swGet("footfeed",fo,8)) g_footFeed=!(fo[0]=='0' && fo[1]==0); puts_(g_footFeed?"v107k footfeed 1: a man on foot the game runs no plan for (after some seat exits) gets the brain's controls queued every frame (FOOTFEED)":"v107k footfeed 0: men without a plan run stand still, as v107j"); flush_(); }   /* s8t509 */
    { char lb[8]; if(swGet("leadbank",lb,8)) g_leadBank=!(lb[0]=='0' && lb[1]==0); puts_(g_leadBank?"v107j leadbank 1: a quick roller far off the line of its dive takes the bank that brings it there in time (LEADBANK)":"v107j leadbank 0: as before"); }
    { char sa[8]; if(swGet("slipaim",sa,8)) g_slipAim=(sa[0]>='0' && sa[0]<='3' && sa[1]==0)?sa[0]-'0':1; if(swGet("divelog",sa,8)) g_diveLog=!(sa[0]=='0' && sa[1]==0); puts_(g_slipAim?"v107h slipaim 1: a bomb dive is steered by the flight path, not by the nose (SLIPAIM)":"v107h slipaim 0: a bomb dive is steered by the nose"); }
    { char lb[8]; if(swGet("latebomb",lb,8)) g_lateBomb=!(lb[0]=='0' && lb[1]==0); puts_(g_lateBomb?"v107h latebomb 1: a bomb run whose impact point has passed the target drops at once or breaks off (LATEBOMB)":"v107h latebomb 0: a bomb run waits for the sideways error alone"); }
    { char dp[8]; if(swGet("divepower",dp,8)) g_divePower=!(dp[0]=='0' && dp[1]==0); puts_(g_divePower?"v107h divepower 1: in a bomb dive the engine comes on when the plane gets too slow to steer (DIVEPOWER)":"v107h divepower 0: the engine idles in every bomb dive"); flush_(); }
    { char dl[8]; if(swGet("dropload",dl,8)) g_dropLoad=!(dl[0]=='0' && dl[1]==0); puts_(g_dropLoad?"v107h dropload 1: a bomb is let go only while it falls away from its own plane (DROPLOAD)":"v107h dropload 0: bomb release as v107g"); flush_(); }   /* s8t508 */
    { char ru[8]; if(swGet("runhold",ru,8)) g_runHold=!(ru[0]=='0' && ru[1]==0); puts_(g_runHold?"v107g runhold 1: on its take-off run a plane steers a turn rate, the rudder gives way when it leans, the ailerons hold the wings level (RUNHOLD)":"v107g runhold 0: take-off run as v107f"); flush_(); }   /* s8t502 */
    { char gf[8]; if(swGet("gunfeed",gf,8)) g_gunFeed=!(gf[0]=='0' && gf[1]==0); puts_(g_gunFeed?"v107f gunfeed 1: a gun whose vehicle has no AI template (BF1918 FlyingPig) gets its gunner's aim and fire (GUNFEED)":"v107f gunfeed 0: gun seats as v107e"); flush_(); }   /* s8t500 */
    { char rk[8]; if(swGet("rowkeep",rk,8)) g_rowKeep=!(rk[0]=='0' && rk[1]==0); puts_(g_rowKeep?"v106v rowkeep 1: a new soldier of a player who has a row relinks that row (ROWKEEP), never a second row":"v106v rowkeep 0: rows as v106u"); flush_(); }   /* s8t478 */
    { char rg[8]; if(swGet("rowguard",rg,8)) g_rowGuard=!(rg[0]=='0' && rg[1]==0); puts_(g_rowGuard?"v106s rowguard 1: a row never takes another player's body (ROWGUARD); a dead / foreign / moved seat body is dropped (SEATSTALE)":"v106s rowguard 0: links as v106r"); flush_(); }   /* s8t464 */
    { char sk[8]; if(swGet("seatkeep",sk,8)) g_seatKeep=!(sk[0]=='0' && sk[1]==0); puts_(g_seatKeep?"v105t seatkeep 1: a seated bot keeps its own soldier through a seat change (RELINKKEEP); v105u: RELINKWHY names the failed test when its own seat relinks":"v105t seatkeep 0: seat changes relink as v105s"); flush_(); }   /* s8t368; s8t369 v105u */
    { char hb[8]; if(swGet("handback",hb,8)){ int s=0; for(int j=0;j<4 && hb[j]>='0' && hb[j]<='9';j++) s=s*10+(hb[j]-'0'); g_handbackMs=s*1000; }   /* v105v HANDBACK */
      if(g_handbackMs){ puts_("v105v handback "); int_(g_handbackMs/1000); puts_(" s: an AI bot is the game's own unless the brain drove (ctl / fly / mv / ddrv) within that time"); }
      else puts_("v105v handback 0: the brain owns every AI bot (v103x); 'native 1' from a brain that steps aside hands them to the game's AI");
      flush_(); }
    hearFix();
#ifndef BF42AI_DEV
    { char sv[8]; int seat=!(swGet("seatswap",sv,8) && sv[0]=='0' && sv[1]==0);   /* v105q: off only for exactly '0', as brainlib/switches.py (default on) */
      puts_("v105q RELEASE build: no debug keys, hardware watch or calibration key reads (build.ps1 -Dev builds them); ");
      if(seat){ CreateThread(0,0,keyThread,0,0,0); puts_(g_keyFocus?"seatswap keys 1 / F1 read while the game window has the focus":"seatswap keys 1 / F1 read (keyfocus 0: also while another window has the focus)"); }
      else puts_("seatswap 0: no key thread"); flush_(); }
#else
    puts_("v105q DEV build (BF42AI_DEV)"); flush_();
    { char hv[8]; if(swGet("hotkeys",hv,8)) g_hotkeys=(hv[0]=='1'); else {   /* v103zw: switches.txt 'hotkeys', else the old hotkeys.txt */
      char fn[300]; int k=0; while(g_dir[k] && k<250){ fn[k]=g_dir[k]; k++; } const char *hn="hotkeys.txt"; for(int i=0;hn[i];i++) fn[k++]=hn[i]; fn[k]=0;   /* v103zv */
      HANDLE hf=CreateFileA(fn,0x80000000u,1,0,3,0x80,0); if(hf!=(HANDLE)-1){ char c=0; u32 rd=0; ReadFile(hf,&c,1,&rd,0); CloseHandle(hf); g_hotkeys=(rd==1 && c=='1'); } }
      puts_(g_hotkeys?"v103zw debug keys F4-F11 ON (hotkeys = 1)":"v103zw debug keys F4-F11 OFF (radio keys free; switches.txt 'hotkeys = 1' turns them on)"); flush_(); }
    CreateThread(0,0,keyThread,0,0,0);
#endif
  }
  return 1;
}
BOOL WINAPI _DllMainCRTStartup(void *h, u32 r, void *x){ return DllMain(h,r,x); }
int _fltused = 0;

/* v104b PLAYERS (USER s8t107: 'record all the player data (assuming I'm not the only player ...) each round'). PlayerManager [0x97D76C] (vt 0x8FDE10)
   keeps its players in a circular list: sentinel = [PM+0x10], first node = [sentinel], node+8 = player, next = [node] (exe 0x57AA10 walks it and
   counts the players whose vt[0x58] is false [V static]). 'players' -> 'players' + one ' P,id,team,alive,x,y,z,name' per HUMAN player (P+0xA8 == 0,
   as the human finder [V]): alive = body [P+0x98] is a soldier body (vt 0x8EB128) whose matrix (body vt[0x3C], as the spawn hook) is readable;
   name = nameOf (spaces -> '_'); at most 64 players. */
static void cmdPlayers(void){ u32 pm=*(u32*)0x97D76C; int k=0, nh=0; char nm[40];
  pktBegin(); puts_("players");
  if(pm && !IsBadReadPtr((void*)pm,0x60) && *(u32*)pm==0x8FDE10u){ u32 head=*(u32*)(pm+0x10);
    u32 n=(head && !IsBadReadPtr((void*)head,4)) ? *(u32*)head : 0;
    while(n && n!=head && k<256 && nh<64 && !IsBadReadPtr((void*)n,12)){ u32 P=*(u32*)(n+8); k++;
      if(P && !IsBadReadPtr((void*)P,0xC8) && *(u32*)P==0x8C44B0u && *(u8*)(P+0xA8)==0){ nh++;
        float x=0,y=0,z=0; int alive=0; u32 body=*(u32*)(P+0x98);
        if(body && !IsBadReadPtr((void*)body,0x420) && *(u32*)body==0x8EB128u){ u32 bv=*(u32*)body;
          if(inText(*(u32*)(bv+0x3C))){ float *m=((float *(__attribute__((thiscall)) *)(void*))*(u32*)(bv+0x3C))((void*)body);
            if(m && !IsBadReadPtr(m,64)){ x=m[12]; y=m[13]; z=m[14]; alive=1; } } }
        nm[0]=0; nameOf(P,nm,32); for(int j=0;nm[j];j++) if(nm[j]==' '||nm[j]==','||nm[j]<33) nm[j]='_';
        puts_(" "); hex_(P); puts_(","); int_(*(int*)(P+0x70)); puts_(","); int_(*(int*)(P+0xAC)); puts_(","); int_(alive); puts_(",");
        flt_(x); puts_(","); flt_(y); puts_(","); flt_(z); puts_(","); puts_(nm[0]?nm:"?"); }
      n=*(u32*)n; } }
  pktEnd(); }
