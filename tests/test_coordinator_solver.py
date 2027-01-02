"""Direct tests of the Dantzig-Wolfe coordinator's solver steps: the branches the
backend's fixed options and well-behaved participants never reach.
"""

from unittest import mock

import numpy as np
import pytest

from emhass.coordinator import lpsolver, master
from emhass.coordinator.interface import Answer
from emhass.coordinator.master import Column, DWCoordinator
from emhass.coordinator.model import (
    BatteryConfig,
    Forecasts,
    GridConnection,
    Horizon,
    SetLimit,
    SiteConfig,
    SubMeter,
)

N = 2


class Stub:
    """A participant that draws `power` kW in the cheaper of two slots."""

    def __init__(self, key, power=1.0, modulating=False, status="ok"):
        self.key, self.max_power_kw, self.modulating = key, power, modulating
        self.status = status

    def _plan(self, slot, status="ok"):
        plan = np.zeros(N)
        plan[slot] = self.max_power_kw
        return Answer(plan, 0.0, np.zeros(N + 1), status)

    def respond(self, query):
        return self._plan(int(np.argmin(query.price_draw)), self.status)

    def baseline(self):
        return self._plan(0)


def _series(*values):
    return np.array(values, dtype=float)


def _forecasts(**extra):
    base = {
        "buy": _series(0.4, 0.1),
        "sell": _series(0.05, 0.05),
        "load": _series(1, 1),
        "solar": _series(0, 0),
    }
    return Forecasts(**(base | extra))


def _coordinator(*participants, forecasts=None, **site):
    cfg = SiteConfig(horizon=Horizon(dt=1.0, hours=float(N)), **{"battery": None} | site)
    return DWCoordinator(cfg, forecasts or _forecasts(), participants=participants)


def _column(first, second, cost=0.0, **kwargs):
    return Column(_series(first, second), np.zeros(N + 1), cost, "test", **kwargs)


# ---------------------------------------------------------------- site validation


@pytest.mark.parametrize(
    "site, message",
    [
        (
            {"submeters": (SubMeter("a", members=("x",)), SubMeter("a", members=("y",)))},
            "two nodes or connections are named 'a'",
        ),
        (
            {
                "connections": (GridConnection("a", members=("x",)),),
                "submeters": (SubMeter("a", members=("y",)),),
            },
            "two nodes or connections are named 'a'",
        ),
        (
            {"submeters": (SubMeter("a", members=("x",)), SubMeter("b", members=("x",)))},
            "behind two sub-meters",
        ),
        (
            {
                "connections": (GridConnection("c", members=("x",)),),
                "submeters": (SubMeter("a", members=("x",)),),
            },
            "behind two sub-meters",
        ),
        (
            {
                "connections": (
                    GridConnection("c", members=("x",)),
                    GridConnection("d", members=("x",)),
                )
            },
            "a device is in two places",
        ),
        ({"submeters": (SubMeter("a", members=("x",), parent="nowhere"),)}, "no parent 'nowhere'"),
        (
            {
                "submeters": (
                    SubMeter("a", members=("x",), parent="b"),
                    SubMeter("b", members=("y",), parent="a"),
                )
            },
            "form a loop",
        ),
        (
            {"set_limits": (SetLimit("l", ("x",), 1.0), SetLimit("l", ("y",), 1.0))},
            "two set limits are named 'l'",
        ),
    ],
)
def test_site_validation_refuses_clashes(site, message):
    with pytest.raises(ValueError, match=message):
        SiteConfig(**site).validate()


# ---------------------------------------------------------------- LP solver steps


def test_lp_is_solved_by_the_pseudo_inverse_when_factorising_fails():
    # min -x0 - 2 x1, x0 + x1 + slack = 4, x0 <= 3, x1 <= 2 -> (2, 2), -6
    A = lpsolver.Triplets((1, 3))
    A[0, 0] = A[0, 1] = A[0, 2] = 1.0
    with mock.patch.object(lpsolver, "_factor", side_effect=np.linalg.LinAlgError) as factor:
        res = lpsolver.linprog(
            _series(-1, -2, 0), A, _series(4), np.zeros(3), _series(3, 2, np.inf)
        )
    assert factor.called
    assert res.status == 0
    assert res.fun == pytest.approx(-6.0, abs=1e-5)


@pytest.mark.parametrize(
    "err, mu, best_err, expected",
    [
        (1e-9, 1.0, 1e-9, (0, "optimal")),
        (1.0, 1e-20, lpsolver.ACCEPT / 2, (0, "optimal (complementarity exhausted)")),
        (1.0, 1e-20, lpsolver.ACCEPT * 2, (2, "stalled")),
        (1.0, 1.0, 1.0, None),
    ],
)
def test_lp_stop_reason(err, mu, best_err, expected):
    assert lpsolver._stop_reason(err, 1e-8, mu, 0.0, best_err) == expected


# ---------------------------------------------------------------- loop control


def test_progress_is_called_at_start_end_and_finish():
    calls = []
    res = _coordinator(Stub("a")).run(max_iter=1, progress=lambda *a: calls.append(a))
    assert calls[0] == (1, 1)
    assert calls[-1] == (-1, 1)
    it, max_iter, blend, bound, runnable = calls[1]
    assert (it, max_iter) == (1, 1)
    assert blend == pytest.approx(res.history[0]["rmp"])
    assert bound == pytest.approx(res.history[0]["lb"])
    assert runnable is None  # no plan is recovered without `anytime`


@pytest.mark.parametrize(
    "values, stall, added, gap_tol, reason, iterations",
    [
        ((100, 99.99999, 99.99998), 2, 1, -1.0, "stalled", 3),  # within tolerance: flat
        ((100, 99.9998, 99.9996, 99.9994, 99.9992), 2, 1, -1.0, "iteration cap", 5),
        ((100, 100, 99, 99, 99), 2, 1, -1.0, "stalled", 5),  # a fall resets the count
        ((100, 100, 100, 100, 100), 0, 1, -1.0, "iteration cap", 5),  # 0: no limit
        ((100,), 2, 0, -1.0, "no new proposals", 1),
        ((100,), 2, 0, 2.0, "converged", 1),  # checked before "no new proposals"
    ],
)
def test_why_the_pricing_loop_stops(values, stall, added, gap_tol, reason, iterations):
    co = _coordinator(Stub("a"))
    solve, left = co.solve_master, iter(values)

    def falling_master(**kwargs):
        # the solve after the loop repeats the last value
        return (next(left, values[-1]), *solve(**kwargs)[1:])

    def no_bound(points, priced, best_lb, center):
        return added, 0.0, center

    with (
        mock.patch.object(co, "solve_master", falling_master),
        mock.patch.object(co, "_price_round", no_bound),
    ):
        res = co.run(max_iter=5, gap_tol=gap_tol, stall=stall, heuristic_columns=False)
    assert (res.stop_reason, res.iterations) == (reason, iterations)


@pytest.mark.parametrize(
    "options, pool, smoothing",
    [({}, "active", 0.5), ({"pool": "full", "smoothing": 0.0}, "full", 0.0)],
)
def test_pool_and_smoothing_choices(options, pool, smoothing):
    co = _coordinator(Stub("a"))
    co.run(max_iter=2, **options)
    assert (co.pool_used, co.smoothing_used) == (pool, smoothing)


# ---------------------------------------------------------------- bounds


def test_a_stand_in_answer_proves_no_bound_but_keeps_its_plan():
    stub = Stub("a")
    co = _coordinator(stub)
    co.seed()
    stub.status = "fallback"
    dev = co.devices[0]
    dev.columns = dev.columns[:1]  # the answer below is new to the pool
    priced = []
    added, best_lb, center = co._price_round(
        [np.concatenate([_series(0.4, 0.1)])], priced, -np.inf, None
    )
    assert (added, best_lb, center, priced) == (1, -np.inf, None, [])
    assert len(dev.columns) == 2


def test_final_bound_counts_plans_added_after_pricing():
    co = _coordinator(Stub("a"))
    co.seed()
    priced = []
    _, best_lb, _ = co._price_round([_series(0.4, 0.1)], priced, -np.inf, None)
    assert co._final_bound(priced) == pytest.approx(best_lb)
    co.devices[0].add(_column(0.0, 0.0, cost=-10.0))
    assert co._final_bound(priced) < best_lb - 5
    co.devices[0].columns.pop()  # pruned: the running minimum still holds it
    assert co._final_bound(priced) < best_lb - 5


# ---------------------------------------------------------------- pools and plans


def test_pruning_keeps_the_support_and_the_newest_columns():
    co = _coordinator(Stub("a"))
    old_used = _column(1, 0, born=0)
    old_unused = _column(2, 0, born=0)
    recent = _column(3, 0, born=4)
    co.devices[0].columns = [old_used, old_unused, recent]
    weights = {"a": _series(1.0, 0.0, 0.0)}
    co._prune_pool(weights, it=5)
    assert co.devices[0].columns == [old_used, recent]
    assert weights["a"].tolist() == [1.0, 0.0]
    assert co.peak_pool == 2


def test_fixing_cuts_only_on_off_pools_to_the_heaviest_runnable_plan():
    co = _coordinator(Stub("onoff"), Stub("smooth", modulating=True))
    blend = _column(0.5, 0.5, runnable=False)
    plan = _column(1, 0)
    co.devices[0].columns = [blend, plan]
    co.devices[1].columns = [blend, plan]
    assert co._fix_onoff({"onoff": _series(0.9, 0.1), "smooth": _series(0.9, 0.1)}) == {"onoff"}
    assert co.devices[0].columns == [plan]
    assert co.devices[1].columns == [blend, plan]


def test_nothing_is_fixed_when_every_device_is_on_off():
    co = _coordinator(Stub("a"), Stub("b"))
    for dev in co.devices:
        dev.columns = [_column(1, 0), _column(0, 1)]
    assert co._fix_onoff({"a": _series(1, 0), "b": _series(1, 0)}) == set()
    assert [len(d.columns) for d in co.devices] == [2, 2]


def test_a_failed_integer_master_falls_back_to_the_heaviest_runnable_plan():
    co = _coordinator(Stub("a"))
    wanted = _column(0, 1)
    co.devices[0].columns = [_column(0.5, 0.5, runnable=False), wanted, _column(1, 0)]
    with mock.patch.object(co, "solve_master", side_effect=RuntimeError):
        plan = co.recover("milp", {"a": _series(0.6, 0.3, 0.1)}, {})
    assert plan["a"].power.tolist() == wanted.power.tolist()


@pytest.mark.parametrize("best_plan_val, expected", [(1.0, True), (3.0, False)])
def test_an_earlier_plan_is_returned_only_when_it_is_better(best_plan_val, expected):
    co = _coordinator(Stub("a"))
    final, incumbent = {"a": _column(1, 0)}, {"a": _column(0, 1)}
    with (
        mock.patch.object(co, "_recover_primal", return_value=final),
        mock.patch.object(co, "score", return_value=2.0),
    ):
        plan, value, used = co._final_plan("milp", {}, {}, False, incumbent, best_plan_val)
    assert used is expected
    assert plan is (incumbent if expected else final)
    assert value == (best_plan_val if expected else 2.0)


def test_links_used_both_ways_are_fixed_and_then_released():
    co = _coordinator(Stub("a"))
    co.seed()
    directions = iter([True, False])

    def fix():
        co.link_fix = {0: np.zeros(N, dtype=bool)}
        return next(directions)

    with (
        mock.patch.object(co, "_fix_directions", side_effect=fix),
        mock.patch.object(co, "recover", wraps=co.recover) as recover,
    ):
        co._recover_primal("milp", None, None)
    assert recover.call_count == 2
    assert co.link_fix == {}


# ---------------------------------------------------------------- master rows


def test_a_further_connection_gets_its_own_tariff_and_pv():
    tariff = (_series(0.7, 0.8), _series(0.2, 0.3))
    co = _coordinator(
        Stub("a"),
        forecasts=_forecasts(pv_arrays={"roof": _series(2, 3)}, tariffs={"c": tariff}),
        connections=(GridConnection("c", members=("roof",)),),
    )
    co._build_meter_block()
    r = co._row["c"]
    assert co.rhs_bal[r * N : (r + 1) * N].tolist() == [-2.0, -3.0]
    costs = [cost.tolist() for rows, cost, _ in co.blocks if rows == [(r, +1.0)]]
    assert costs == [tariff[0].tolist()]


def test_each_master_battery_follows_its_own_dynamics_and_target():
    small = BatteryConfig(capacity_kwh=4.0, soc_initial_frac=0.25)
    large = BatteryConfig(capacity_kwh=8.0, soc_initial_frac=0.75)
    cfg = SiteConfig(horizon=Horizon(dt=1.0, hours=float(N)), battery=small, batteries=(large,))
    co = DWCoordinator(cfg, _forecasts(), soe_targets={"battery1": 5.0})
    co.seed()
    plans = co.solve_master()[4]
    for key, b in (("battery", small), ("battery1", large)):
        power, soe = plans[key].power, plans[key].trajectory
        assert soe[0] == pytest.approx(b.capacity_kwh * b.soc_initial_frac)
        stored = b.eta_c * np.maximum(power, 0) + np.minimum(power, 0) / b.eta_d
        assert np.diff(soe) == pytest.approx(stored, abs=1e-5)
    assert plans["battery1"].trajectory[-1] == pytest.approx(5.0, abs=1e-5)


# ---------------------------------------------------------------- dual centring


@pytest.mark.parametrize(
    "side, target, y, red",
    [
        (1, 10.0, 3.0, 0.0),  # stops where the reduced cost reaches zero
        (1, 2.0, 2.0, 1.0),
        (0, 10.0, 0.0, 3.0),  # a basic variable pins the row
    ],
)
def test_a_dual_moves_only_as_far_as_its_reduced_costs_allow(side, target, y, red):
    system = master._DualSystem(
        y=_series(0.0),
        red=_series(3.0),
        cols=np.array([0]),
        vals=_series(1.0),
        start=np.array([0, 1]),
        free=np.array([True]),
        side=np.array([side]),
    )
    system.move([(0, 1.0)], target)
    assert (system.y[0], system.red[0]) == (y, red)


# ---------------------------------------------------------------- anytime plans


def test_anytime_records_each_iteration_and_keeps_the_best_plan(capsys):
    co = _coordinator(Stub("a"))
    values = iter([1.0, 3.0])
    plans = iter([{"a": _column(1, 0)}, {"a": _column(0, 1)}])
    with (
        mock.patch.object(co, "recover", side_effect=lambda *a, **k: next(plans)),
        mock.patch.object(co, "score", side_effect=lambda plan: next(values)),
        mock.patch.object(co, "parts", return_value={}),
    ):
        first = co._snapshot("milp", {}, {}, np.inf, None)
        second = co._snapshot("milp", {}, {}, first[1], first[2])
    assert [r[0]["plan_value"] for r in (first, second)] == [1.0, 3.0]
    assert second[0]["best_plan"] == second[1] == 1.0
    assert second[2]["a"].power.tolist() == [1.0, 0.0]

    res = _coordinator(Stub("a")).run(max_iter=2, anytime=True, verbose=True)
    assert res.history[0]["best_plan"] == res.history[0]["plan_value"]
    assert "  it  1  rmp" in capsys.readouterr().out
