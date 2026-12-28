import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from types import SimpleNamespace
from unittest.mock import Mock
from inventcraft.ui.airflow_ui import Airflow
from inventcraft.ui.simulation_ui import Simulation

for cls in (Simulation, Airflow):
    ui = cls.__new__(cls)
    ui.study = SimpleNamespace(name="same", revision=1)
    updated = SimpleNamespace(name="same", revision=2)
    ui._studies = lambda: [updated]
    ui.sync, ui.drop_result = Mock(), Mock()
    ui.kept, ui.old = {"same": object()}, {"same"}
    ui._bring_back = Mock()
    ui.open("same")
    assert ui.study == updated
    ui.open("same")
    ui.drop_result.assert_called_once()
    ui.sync.assert_called_once()
    if cls is Airflow:
        assert "same" not in ui.kept
        ui._bring_back.assert_not_called()

print('all passed')
