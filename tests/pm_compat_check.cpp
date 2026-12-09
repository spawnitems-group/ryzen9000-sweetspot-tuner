// Host test for the PM-table compatibility probe (no Windows, no hardware): g++ -std=c++17 tests/pm_compat_check.cpp -o pm_check && pm_check
// Synthetic tables at the verified 0x620205 offsets must pass; shifted layouts and random data must fail.
#include <vector>
#include <cmath>
#include <cstdio>
#include <random>
#include "../zen5_pm_compat.h"
std::vector<float> base(){
  std::vector<float> f(560,0.0f);
  std::mt19937 r(1); std::uniform_real_distribution<float> u(0,1);
  for(auto&x:f) x=u(r)*2.0f;   // filler: small floats like many PM fields
  f[2]=260; f[3]=212; f[8]=165; f[9]=140; f[10]=95; f[11]=82; f[19]=1.18f; f[49]=1.21f; f[53]=1.25f;
  f[63]=230; f[64]=205; f[71]=2100; f[27]=5.95f;
  for(int c=0;c<16;++c){ f[301+c]=11; f[317+c]=1.2f; f[333+c]=75+c*0.5f; f[349+c]=5.6f; f[365+c]=5.4f; }
  return f;
}
int main(){
  int bad=0;
  auto f=base(); bool ok=pm_layout_compatible(f); printf("verified-like table: %s\n", ok?"compatible":"REJECTED"); if(!ok) bad++;
  auto idle=base(); idle[3]=35; idle[9]=20; idle[64]=40; idle[11]=42; for(int c=0;c<16;++c) idle[333+c]=40;
  ok=pm_layout_compatible(idle); printf("idle table: %s\n", ok?"compatible":"REJECTED"); if(!ok) bad++;
  int acc=0;
  for(int sh: {-8,-4,-2,-1,1,2,3,4,8,16,32}){
    auto g=base(); std::vector<float> h(g.size(),0.5f);
    for(size_t i=0;i<g.size();++i){ long j=(long)i-sh; if(j>=0 && j<(long)g.size()) h[i]=g[j]; }
    bool c=pm_layout_compatible(h); if(c) acc++;
    printf("shift %+d: %s\n", sh, c?"ACCEPTED (bad)":"rejected");
  }
  std::mt19937 r(7); std::uniform_real_distribution<float> u(0,400); int racc=0;
  for(int k=0;k<100000;++k){ std::vector<float> h(560); for(auto&x:h) x=u(r); if(pm_layout_compatible(h)) racc++; }
  printf("random tables accepted: %d / 100000\n", racc);
  printf("short table: %s\n", pm_layout_compatible(std::vector<float>(100,1.f))?"ACCEPTED (bad)":"rejected");
  if(acc||racc) bad++;
  printf(bad? "FAIL\n":"ALL OK\n"); return bad;
}
