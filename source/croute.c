/* croute_c.dll (s8t513 CROUTE): the cell loop of brainlib/vnav.VNav.step for land routes and the straight-line tests of its smoothing, number for number the same as the Python (same order of
   additions, same queue order). Written by the BattleGroup42 player who reported it (patch of 2026-12-28), checked here. A CHANGE OF THE COSTS IN vnav.py MUST BE MADE HERE TOO:
   tools/sim/croutecheck.py compares both. Built by build_croute.ps1; no libraries, no Windows functions. brainlib/croute.py loads it, without it the Python does the work */
typedef unsigned char u8; typedef struct { double f; int k; int pad; } Q;
typedef double (*EX)(int);
typedef struct {
  int w, h, g, goal_only; double c, hf, D2;
  const u8 *grid, *edge, *wall, *road, *near, *nearn, *bank, *slip, *ford, *hu, *cbin, *vdf, *vdm, *dyn;
  const double *hollow, *pline, *dear, *lwx, *rg, *hd, *hgt, *hyp, *hp;
  double road_off, near_x, near_road, clut_x, clut_n, bank_x, slip_x, dyn_x, ford_x, edge_x, vdeck_x, ford_s, hr1, hr2, hr3, hr4;
  double *cost; int *prev; double *exv; u8 *exs; Q *q; long long qn, qmax; long long n, cap;
  double best_h; int best_k, k; double f; EX ex; int cells, err;
  const u8 *blk, *zone, *expo; const double *tile; const int *tx, *tz; int tw, nat; double expo_q, zone_x; /* the usual prices as data: blocked cells, threat tiles, sight table, dear zone */
} S;
static const int OX[8]={1,0,1,1,-1,0,-1,-1}, OZ[8]={0,1,1,-1,0,-1,-1,1};   /* vnav.EDGE_DIRS */
static inline double absd(double x){ return x<0?-x:x; }
static inline int lt(double f,int k,const Q*b){ return f<b->f || (f==b->f && k<b->k); }
static void push(S*s,double f,int k){ long long i=s->qn++; Q*q=s->q; while(i>0){ long long p=(i-1)>>1; if(!lt(f,k,q+p)) break; q[i]=q[p]; i=p; } q[i].f=f; q[i].k=k; }
static Q pop(S*s){ Q*q=s->q, r=q[0], l=q[--s->qn]; long long n=s->qn, i=0; if(n>0){ for(;;){ long long c=2*i+1; if(c>=n) break; if(c+1<n && lt(q[c+1].f,q[c+1].k,q+c)) c++; if(!lt(q[c].f,q[c].k,&l)) break; q[i]=q[c]; i=c; } q[i]=l; } return r; }
static inline double exc(S*s,int k,int*no){ /* the caller's own price of a cell, asked for once */
  if(s->nat){ double v=0.0; if(s->blk&&s->blk[k]){ *no=1; return 0.0; } *no=0;
    if(s->tile) v=s->tile[(long long)s->tz[k/s->w]*s->tw+s->tx[k%s->w]]; if(s->expo) v=v+s->expo[k]*s->expo_q; if(s->zone) v=v+(s->zone[k]?s->zone_x:0.0); return v; }
  if(!s->ex){ *no=0; return 0.0; }
  if(!s->exs[k]){ double v=s->ex(k); s->cells++; if(v!=v) s->exs[k]=2; else { s->exs[k]=1; s->exv[k]=v; } }
  *no = s->exs[k]==2; return s->exv[k]; }
/* 0 = goes on, 1 = goal cell on top (k, f), 2 = cap reached (k, f), 3 = queue empty, 4 = queue full */
__declspec(dllexport) int cr_run(S*s,long long max){
  const int w=s->w,h=s->h; const double c=s->c,D2=s->D2,hf=s->hf; const int gx=s->g%w, gz=s->g/w; double*cost=s->cost;
  while(max-->0){
    if(!s->qn) return 3; if(s->qn+8>s->qmax) return 4; if(s->err) return 5;
    Q t=pop(s); int k=t.k; double ck=cost[k]; int kx=k%w,kz=k/w; int dx=kx-gx,dz=kz-gz; double hk=s->hyp[(dz<0?-dz:dz)*w+(dx<0?-dx:dx)];
    if(t.f>ck+hk*hf+1e-6) continue;
    if(s->best_k<0||hk<s->best_h){ s->best_h=hk; s->best_k=k; }
    if(k==s->g){ s->k=k; s->f=t.f; return 1; }
    s->n++; if(s->n>s->cap){ s->n--; s->k=k; s->f=t.f; return 2; }
    int ek=s->edge[k];
    for(int di=0;di<8;di++){
      int ox=OX[di],oz=OZ[di],a=kx+ox,b=kz+oz,no; if(a<0||a>=w||b<0||b>=h) continue;
      int nk=b*w+a, dg=ox&&oz; double len=dg?D2:1.0,e,nc;
      if(s->vdf&&(s->vdf[k]||s->vdf[nk])){
        if(!((s->vdm[k]>>di)&1)) continue;
        e=exc(s,nk,&no); if(no) continue;
        nc=ck+len*c*(1.0+e+s->vdeck_x+(s->dyn[nk]?s->dyn_x:0.0)+(s->lwx?s->lwx[nk]:0.0));
      } else {
        int fo=s->ford&&(s->ford[nk]||s->ford[k]);
        if(s->grid[nk]&&!(fo&&s->ford[nk])) continue;
        if(fo&&absd(s->hgt[nk]-s->hgt[k])>s->ford_s*len) continue;
        if(dg){ int q1=kz*w+a,q2=b*w+kx; if((s->grid[q1]||s->grid[q2])&&!(fo&&(!s->grid[q1]||s->ford[q1])&&(!s->grid[q2]||s->ford[q2]))) continue; }
        e=exc(s,nk,&no); if(no) continue;
        if(s->road&&!s->road[nk]) e+=s->road_off;
        if(s->near&&s->near[nk]){ e+=(!s->road||s->road[nk]!=2)?s->near_x:s->near_road; if(s->nearn){ int m=s->nearn[nk]; e+=s->clut_x*(m<s->clut_n?(double)m:s->clut_n)/s->clut_n; } }
        if(s->bank&&s->bank[nk]) e+=s->bank_x;
        if(s->slip&&s->slip[nk]) e+=s->slip_x;
        if(s->hollow) e+=s->hollow[nk];
        if(s->pline) e+=s->pline[nk];
        if(s->dear) e+=s->dear[nk];
        if(s->lwx) e+=s->lwx[nk];
        if(s->hp){ int b_; if(s->cbin) b_=s->cbin[(long long)k*8+di]; else { double r=s->hgt[nk]-s->hgt[k]; if(dg) r*=0.7071; b_=r<s->hr1?0:r>=s->hr4?4:r>=s->hr3?3:r>=s->hr2?2:1; }
          if(b_&&!(s->hu&&(s->hu[nk]||s->hu[k]))) e+=s->hp[b_]; }
        if(s->rg) e+=s->rg[nk];
        if(s->dyn[nk]) e+=s->dyn_x;
        if(fo) e+=s->ford_x; else if((ek>>di)&1){ if(s->wall&&((s->wall[k]>>di)&1)) continue; e+=s->edge_x; }
        if(s->hd) e+=s->hd[nk];
        nc=ck+len*c*(1.0+e);
      }
      if(nc<cost[nk]){ cost[nk]=nc; s->prev[nk]=k; dx=a-gx; dz=b-gz; push(s,nc+s->hyp[(dz<0?-dz:dz)*w+(dx<0?-dx:dx)]*hf,nk); }
    }
  }
  return 0; }

/* the straight-line tests of the smoothing (vnav._keeps_low / _keeps_hidden / _keeps_road / _climb_cost), c = a power of two */
typedef struct { double x0,z0,c; int w,h; const u8*road,*hu; const unsigned short*gh; double gx0,gz0,gs,gq,r1,r2,r3,r4; int nx,nz; } G;
static inline double sq(double x){ __asm__("sqrtsd %0,%0":"+x"(x)); return x; }
static inline int fl(double x){ int i=(int)x; return i>x?i-1:i; }
static inline int cell(const G*g,double x,double z){ int a=fl((x-g->x0)/g->c), b=fl((z-g->z0)/g->c); return a>=0&&a<g->w&&b>=0&&b<g->h?b*g->w+a:-1; }
static inline double ground(const G*g,double x,double z){ double u=(x-g->gx0)/g->gs,v=(z-g->gz0)/g->gs; u=u<0.0?0.0:u>g->nx-1.0?g->nx-1.0:u; v=v<0.0?0.0:v>g->nz-1.0?g->nz-1.0:v;
  int i=(int)u,j=(int)v; double fu=u-i,fv=v-j; long long o=(long long)j*g->nx+i; int a=i<g->nx-1?1:0,b=j<g->nz-1?g->nx:0; const unsigned short*H=g->gh;
  return g->gq*((H[o]*(1.0-fu)+H[o+a]*fu)*(1.0-fv)+(H[o+b]*(1.0-fu)+H[o+b+a]*fu)*fv); }
__declspec(dllexport) double cr_climb(const G*g,double ax,double az,double bx,double bz,const double*hp){
  double dx=bx-ax,dz=bz-az,d=sq(dx*dx+dz*dz); if(d<0.5) return 0.0;
  if(g->hu){ int k=cell(g,ax,az); if(k>=0&&g->hu[k]) return 0.0; k=cell(g,bx,bz); if(k>=0&&g->hu[k]) return 0.0; }
  int n=(int)(d/2.0+0.5); if(n<1) n=1; double s=d/n,ux=dx/d*s,uz=dz/d*s,out=0.0,h0=ground(g,ax-ux*0.5,az-uz*0.5),h1=ground(g,ax+ux*0.5,az+uz*0.5);
  for(int t=0;t<n;t++){ double h2=ground(g,ax+ux*(t+1.5),az+uz*(t+1.5)),r=(h2-h0)/(2.0*s); h0=h1; h1=h2; if(r>=g->r1) out+=s*hp[r>=g->r4?4:r>=g->r3?3:r>=g->r2?2:1]; }
  return out; }
__declspec(dllexport) int cr_low(const G*g,double ax,double az,double bx,double bz,double lim,const double*hp){
  double dx=bx-ax,dz=bz-az; int n=(int)(sq(dx*dx+dz*dz)/g->c); if(n<1) n=1; double s=0.0,px=ax,pz=az;
  for(int t=1;t<=n;t++){ double qx=ax+dx*t/n,qz=az+dz*t/n; s+=cr_climb(g,px,pz,qx,qz,hp); px=qx; pz=qz; if(s>lim) return 0; } return 1; }
__declspec(dllexport) int cr_hidden(const G*g,double ax,double az,double bx,double bz,double lim,const u8*B,double q){
  double dx=bx-ax,dz=bz-az,d=sq(dx*dx+dz*dz); int n=(int)(d/3.0); if(n<1) n=1; q*=d/n; double s=0.0;
  for(int t=0;t<n;t++){ double f=(t+0.5)/n; int k=cell(g,ax+dx*f,az+dz*f); if(k>=0){ s+=B[k]*q; if(s>lim) return 0; } } return 1; }
__declspec(dllexport) int cr_road(const G*g,double ax,double az,double bx,double bz,double lim){
  double dx=bx-ax,dz=bz-az,d=sq(dx*dx+dz*dz); if(d<=lim) return 1; int n=(int)(d/2.0); if(n<1) n=1; double s=d/n,off=0.0;
  for(int t=0;t<n;t++){ double f=(t+0.5)/n; int k=cell(g,ax+dx*f,az+dz*f); if(k<0||!g->road[k]){ off+=s; if(off>lim) return 0; } } return 1; }
__declspec(dllexport) int cr_size(void){ return (int)sizeof(S); }
__declspec(dllexport) int cr_gsize(void){ return (int)sizeof(G); }

int _fltused=0;
int __stdcall DllMain(void*a,unsigned b,void*c){ return 1; }
