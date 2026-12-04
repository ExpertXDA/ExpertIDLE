#ifndef EXPERT_SETUP_COMMON_H
#define EXPERT_SETUP_COMMON_H
#include "win32_min.h"
#define CAP 32768u
static inline unsigned wl(CW s){unsigned n=0;if(s)while(s[n])n++;return n;}
static inline int weq(CW a,CW b){unsigned i=0;while(a[i]&&a[i]==b[i])i++;return a[i]==b[i];}
static inline int wcat(PW out,unsigned cap,CW s){if(!cap)return 0;unsigned n=wl(out),i=0;if(n>=cap)return 0;while(s[i]){if(n+i+1>=cap){out[n+i]=0;return 0;}out[n+i]=s[i];i++;}out[n+i]=0;return 1;}
static inline int wcopy(PW out,unsigned cap,CW s){if(!cap)return 0;out[0]=0;return wcat(out,cap,s);}
static inline int join(PW out,unsigned cap,CW root,CW suffix){return wcopy(out,cap,root)&&wcat(out,cap,L"\\")&&wcat(out,cap,suffix);}
static inline void zero(void *p,SIZE_T n){BYTE *b=(BYTE*)p;while(n--)*b++=0;}
static inline void decimal(PW out,unsigned cap,unsigned long long n){WCHAR tmp[24];unsigned c=0;do{tmp[c++]=(WCHAR)('0'+n%10);n/=10;}while(n&&c<23);if(c+1>cap){out[0]=0;return;}for(unsigned i=0;i<c;i++)out[i]=tmp[c-1-i];out[c]=0;}
/* Standard Windows CRT argv quoting, including trailing backslashes. */
static inline int quote(PW out,unsigned cap,CW text){
 if(!wcat(out,cap,L"\""))return 0;
 unsigned slash=0;for(unsigned i=0;;i++){
  WCHAR c=text[i];if(c=='\\'){slash++;continue;}
  if(c=='\"'||!c){for(unsigned j=0;j<slash*2;j++)if(!wcat(out,cap,L"\\"))return 0;}
  else for(unsigned j=0;j<slash;j++)if(!wcat(out,cap,L"\\"))return 0;
  slash=0;if(!c)break;if(c=='\"'&&!wcat(out,cap,L"\\"))return 0;
  WCHAR one[2]={c,0};if(!wcat(out,cap,one))return 0;
 }return wcat(out,cap,L"\" ");
}
static inline int exists(CW p){return GetFileAttributesW(p)!=0xffffffffu;}
static inline int write_bytes(CW p,const void *data,DWORD size,DWORD disposition){
 HANDLE f=CreateFileW(p,0x40000000,1,0,disposition,0x80,0);if(f==INVALID_HANDLE)return 0;
 DWORD n=0;BOOL ok=WriteFile(f,data,size,&n,0);if(ok)ok=FlushFileBuffers(f);CloseHandle(f);return ok&&n==size;
}
static inline int sha256(const BYTE *data,DWORD size,BYTE result[32]){
 HANDLE h=0;if(BCryptOpenAlgorithmProvider(&h,L"SHA256",0,0)<0)return 0;
 LONG status=BCryptHash(h,0,0,(BYTE*)data,size,result,32);BCryptCloseAlgorithmProvider(h,0);return status>=0;
}
static inline int byte_equal(const BYTE *a,const BYTE *b,unsigned n){unsigned diff=0;for(unsigned i=0;i<n;i++)diff|=a[i]^b[i];return !diff;}
#endif
