"""2체(수급선+벙커링선) 계류 상대동요 — Capytaine BEM 행렬을 이용한 시간별 응답 계산.

시제품 v7의 sim/hourly.py와 같은 물리(파랑주파수 응답 + 횡류 항력 통계적 선형화 +
Newman 저주파 표류력 + Davenport 돌풍)를 한 시간 단위 함수로 분리한 운영용 모듈.
입력: 유의파고 hs(m), 평균주기 tm(s), 파향 wave_from(°), 풍향 wind_from(°), 풍속 ws(m/s)
출력: 매니폴드 위치 1시간 최대 상대변위 surge·sway(m)
"""
import math, os
import numpy as np

RHO, G, DEPTH, RHOA = 1025.0, 9.81, 50.0, 1.225
WIND = {'b': (32.2, 6.5), 'g': (32.2, 6.7), 'p': (38.0, 24.0)}
BVW = (22.0, 10.0)
LIMIT_SURGE, LIMIT_SWAY = 1.0, 0.75          # 매니폴드 상대변위 허용치(m)
CASES = {'b': '드라이벌크선 37,435GT', 'g': '가스운반선 29,729GT', 'p': 'PCTC 68,903GT'}
_HERE = os.path.dirname(os.path.abspath(__file__))


def _wavenum(w):
    k = w * w / G
    for _ in range(30):
        k = w * w / (G * math.tanh(k * DEPTH))
    return k


def _jonswap(om, hs, tp):
    wp = 2 * np.pi / tp
    s = np.where(om <= wp, 0.07, 0.09)
    r = np.exp(-((om - wp) ** 2) / (2 * s * s * wp * wp))
    return (5 / 16) * hs * hs * wp ** 4 / om ** 5 * np.exp(-1.25 * (wp / om) ** 4) * 3.3 ** r * (1 - 0.287 * np.log(3.3))


class Pair:
    """선종·적재 한 경우의 계류 2체 모델."""

    def __init__(self, key, load):
        Z = np.load(os.path.join(_HERE, 'model', f'{key}_{load}.npz'))
        self.key = key
        self.M, self.Kh, self.Am, self.Bm, self.Fe = Z['M'], Z['Kh'], Z['Am'], Z['Bm'], Z['Fe']
        self.om, self.thf, self.Km = Z['omegas'], Z['theta_from'], Z['K10']
        self.Rx, self.Ry = Z['Rx'], Z['Ry']
        self.dsh = {'Surge': Z['dsh_su'], 'Sway': Z['dsh_sw']}
        self.dbv = {'Surge': Z['dbv_su'], 'Sway': Z['dbv_sw']}
        L1, T1, L2, T2, B1, B2 = (float(Z[k]) for k in ('L1', 'T1', 'L2', 'T2', 'B1', 'B2'))
        self.L1, self.T1, self.L2, self.T2 = L1, T1, L2, T2
        self.y2 = -(B1 / 2 + 3.3 + B2 / 2)
        self.Ad = [L1 * T1, L2 * T2]
        om = self.om
        self.nw = len(om); self.dw = om[1] - om[0]
        Dr = np.zeros((self.nw, 12, 12))
        for o in (3, 9):                      # 롤 점성 감쇠 임계 10%
            I44 = self.M[o, o] + self.Am[:, o, o]; C44 = self.Kh[o, o]
            Dr[:, o, o] = 2 * 0.10 * np.sqrt(np.maximum(C44 * I44, 0))
        self.base = -om[:, None, None] ** 2 * (self.M[None] + self.Am) - 1j * om[:, None, None] * (self.Bm + Dr) + (self.Kh + self.Km)[None]
        self.kk = np.array([_wavenum(w) for w in om])
        self.A0, self.B0 = self.Am[0], self.Bm[0]

    def _uinc(self, th_from, Lb, Tb, yb):
        om, kk = self.om, self.kk
        bc = math.radians((180 - th_from) % 360); cb, sb = math.cos(bc), math.sin(bc)
        amp = om * np.cosh(kk * (DEPTH - Tb / 2)) / np.sinh(kk * DEPTH)
        avg = np.sinc(kk * cb * Lb / 2 / np.pi)
        return amp * avg * sb * np.exp(1j * kk * yb * sb)

    def response(self, hs, tm, wave_from, wind_from, ws, Cd=0.8):
        """1시간 최대 상대변위(surge, sway, 저주파 surge, 저주파 sway) m."""
        if hs is None or tm is None or wave_from is None:
            return None
        if hs <= 0.05 and (ws or 0) < 0.5:
            return (0.0, 0.0, 0.0, 0.0)
        ws = ws or 0.0
        wind_from = wave_from if wind_from is None else wind_from
        # 벙커링선은 바람 아래쪽에 접현(STS 관행) — 선수 방향을 바람 쪽으로 두고 파향을 상대각으로 환산
        b = ((wave_from - wind_from + 540) % 360) - 180
        th = 360 - b if b >= 0 else 360 + b
        th = min(max(th, 180), 360)
        thf = self.thf
        k = min(len(thf) - 2, int((th - 180) // 30)); f = (th - thf[k]) / 30
        F = self.Fe[:, k] * (1 - f) + self.Fe[:, k + 1] * f
        om, dw, nw = self.om, self.dw, self.nw
        S = _jonswap(om, hs, max(tm, 2.0) / 0.9)
        U1 = self._uinc(th, self.L1, self.T1, 0.0); U2 = self._uinc(th, self.L2, self.T2, self.y2)
        bd = np.zeros(2)
        for _ in range(6):                    # 횡류 항력 등가 감쇠 반복(통계적 선형화)
            Zt = self.base.copy(); Zt[:, 1, 1] -= 1j * om * bd[0]; Zt[:, 7, 7] -= 1j * om * bd[1]
            Fd = F.copy(); Fd[:, 1] += bd[0] * U1; Fd[:, 7] += bd[1] * U2
            X = np.linalg.solve(Zt, Fd[..., None])[..., 0]
            V1 = -1j * om * X[:, 1] - U1; V2 = -1j * om * X[:, 7] - U2
            s1 = math.sqrt(np.sum(S * np.abs(V1) ** 2) * dw); s2 = math.sqrt(np.sum(S * np.abs(V2) ** 2) * dw)
            nb = np.array([math.sqrt(8 / math.pi) * 0.5 * RHO * Cd * self.Ad[0] * s1, math.sqrt(8 / math.pi) * 0.5 * RHO * Cd * self.Ad[1] * s2])
            done = np.all(np.abs(nb - bd) <= 0.02 * np.maximum(nb, 1)); bd = nb
            if done:
                break
        rx = X @ self.Rx; ry = X @ self.Ry
        mx = np.sum(S * np.abs(rx) ** 2) * dw; my = np.sum(S * np.abs(ry) ** 2) * dw
        Dd = {ax: (self.dsh[ax][:, k] * (1 - f) + self.dsh[ax][:, k + 1] * f, self.dbv[ax][:, k] * (1 - f) + self.dbv[ax][:, k + 1] * f) for ax in ('Surge', 'Sway')}
        idx = [0, 6, 1, 7]
        Aw = np.array([WIND[self.key][0] * WIND[self.key][1], BVW[0] * BVW[1], 0, 0])
        lx = ly = 0.0
        M, A0, B0, Kh, Km = self.M, self.A0, self.B0, self.Kh, self.Km
        for j in range(1, 15):                # 저주파: Newman 근사 표류력 + Davenport 돌풍
            mu = j * dw; SF = np.zeros((4, 4))
            n = np.arange(nw - j)
            w = 8 * S[n] * S[n + j] * dw
            V = np.stack([(Dd['Surge'][0][n] + Dd['Surge'][0][n + j]) / 2, (Dd['Surge'][1][n] + Dd['Surge'][1][n + j]) / 2,
                          (Dd['Sway'][0][n] + Dd['Sway'][0][n + j]) / 2, (Dd['Sway'][1][n] + Dd['Sway'][1][n + j]) / 2])
            SF += (V * w) @ V.T
            if ws > 0.5:
                fq = mu / (2 * math.pi); x = 1200 * fq / ws
                Su = 4 * 0.002 * ws * ws * x * x / (fq * (1 + x * x) ** (4 / 3)) / (2 * math.pi)
                fw = RHOA * Aw * ws; SF += np.outer(fw, fw) * Su
            Zl = -mu ** 2 * (M + A0) - 1j * mu * (B0 + np.diag([0, bd[0], 0, 0, 0, 0, 0, bd[1], 0, 0, 0, 0])) + Kh + Km
            a_, b_ = 0, 6
            mr = (M[a_, a_] + A0[a_, a_]) * (M[b_, b_] + A0[b_, b_]) / ((M[a_, a_] + A0[a_, a_]) + (M[b_, b_] + A0[b_, b_]))
            cc = 2 * 0.10 * math.sqrt(max(Km[b_, b_], 1) * mr)
            Zl[a_, a_] -= 1j * mu * cc; Zl[b_, b_] -= 1j * mu * cc; Zl[a_, b_] += 1j * mu * cc; Zl[b_, a_] += 1j * mu * cc
            Zi = np.linalg.inv(Zl)[:, idx]
            gx = self.Rx @ Zi; gy = self.Ry @ Zi
            lx += np.real(np.conj(gx) @ SF @ gx) * dw; ly += np.real(np.conj(gy) @ SF @ gy) * dw
        tz = max(tm, 2.0) / 0.9 * 0.71
        fW = math.sqrt(2 * math.log(3600 / max(tz, 1))); fL = math.sqrt(2 * math.log(3600 / 30))
        wx, wy = math.sqrt(mx) * fW, math.sqrt(my) * fW
        Lx, Ly = math.sqrt(max(lx, 0)) * fL, math.sqrt(max(ly, 0)) * fL
        return (math.hypot(wx, Lx), math.hypot(wy, Ly), Lx, Ly)


_cache = {}


def pair(key, load):
    if (key, load) not in _cache:
        _cache[(key, load)] = Pair(key, load)
    return _cache[(key, load)]
