#!/opt/anaconda3/bin/python3
"""Slope-only tables for other friction angles (the full curvature table is only built for phi 20)."""
from ideal import *
from ideal import _one
from concurrent.futures import ProcessPoolExecutor
if __name__ == '__main__':
    S._load()
    for phi in tuple(float(v) for v in sys.argv[1:]) or (15.0, 25.0, 30.0):
        betas = [phi + 2.5] + [b for b in range(5, 70, 5) if b > phi]
        with ProcessPoolExecutor(5) as ex: T = np.array(list(ex.map(_one, [(b, 0, 0, phi) for b in betas])))
        T = np.broadcast_to(T[:, None, None], (len(betas), 3, 3, 5)).copy()
        np.savez(Path(__file__).parent / f'tables/phi{phi:g}.npz', phi=phi, betas=betas, kss=[-1, 0, 1], kts=[-1, 0, 1], T=T)
        print(phi, np.c_[betas, T[:, 1, 1, :4].round(3)].tolist())
