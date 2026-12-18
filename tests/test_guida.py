"""Profilo di progetto e sopraelevazione in curva."""
import numpy as np

from mesh import strada

from test_tappa2 import _FlatDem, _Frame


def test_superelevation_inside_lower_and_crown_on_straight():
    # anello circolare di raggio 100 m percorso in senso antiorario: tutte curve a sinistra
    t = np.linspace(0, 2 * np.pi, 160, endpoint=False)
    xy = np.column_stack([100 * np.cos(t), 100 * np.sin(t)])
    net, _ = strada.network_from_route(xy, None, {}, closed=True)
    net.solve_profile(np.full(len(net.xy), 500.0), design=100.0)
    i = len(net.xy) // 3
    p, tg = net.xy[i], net.tangent[i]
    left = p + np.array([-tg[1], tg[0]]) * 2.0
    right = p - np.array([-tg[1], tg[0]]) * 2.0
    zl, zc, zr = net.height(np.array([left, p, right]))
    # sinistra (interno) più bassa, destra più alta: pendenza unica verso l'interno
    assert zl < zc < zr
    slope = (zr - zl) / 4.0
    assert 0.03 < slope < 0.071
    # rettilineo: schiena d'asino simmetrica al 2,5%
    xs = np.column_stack([np.linspace(0, 400, 201), np.zeros(201)])
    net2, _ = strada.network_from_route(xs, None, {}, closed=False)
    net2.solve_profile(np.full(len(net2.xy), 500.0), design=100.0)
    zl, zc, zr = net2.height(np.array([[200, 2.0], [200, 0.0], [200, -2.0]]))
    assert abs(zl - zr) < 1e-6 and abs((zc - zl) / 2.0 - strada.CROWN) < 1e-6


def test_design_profile_removes_undulations():
    # salita al 6% con ondulazioni di ±0,3 m ogni 80 m (come gli errori del rilievo): il profilo di
    # progetto deve tornare quasi una livelletta unica restando vicino al terreno
    s = np.arange(0, 800, 2.0)
    xy = np.column_stack([s, np.zeros_like(s)])
    net, _ = strada.network_from_route(xy, None, {}, closed=False)
    x = net.xy[:, 0]
    z_raw = 0.06 * x + 0.3 * np.sin(2 * np.pi * x / 80.0)
    net.solve_profile(z_raw, wavelength=30.0, design=100.0)
    g = np.gradient(net.z, strada.STEP)[20:-20]
    assert np.ptp(g) < 0.012                       # pendenza quasi costante (variazione < 1,2 punti)
    assert np.abs(net.z - z_raw).max() < 0.6
    net.solve_profile(z_raw, wavelength=30.0, design=0.0)
    g0 = np.gradient(net.z, strada.STEP)[20:-20]
    assert np.ptp(g0) > 2 * np.ptp(g)              # senza profilo di progetto le ondulazioni restano


def test_hairpin_widening():
    t = np.linspace(-np.pi / 2, np.pi / 2, 40)
    arc = np.column_stack([15 * np.cos(t), 15 * np.sin(t)])
    xy = np.vstack([np.column_stack([np.linspace(-100, 0, 51)[:-1], np.full(50, -15.0)]), arc,
                    np.column_stack([np.linspace(0, -100, 51)[1:], np.full(50, 15.0)])])
    net, _ = strada.network_from_route(xy, None, {}, closed=False)
    w = net.width
    assert w.max() > w.min() + 2.0                 # il tornante (raggio 15 m) è più largo
