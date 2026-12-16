import os
import json
import html
import pathlib
import re
import sys
import tempfile
import types
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "an-print" / "src"))
sys.path.insert(0, str(ROOT / "an-calcs" / "src"))


class _Layout(dict):
    def __getattr__(self, name):
        return self.get(name)

    def __setattr__(self, name, value):
        self[name] = value


class _Widget:
    def __init__(self, value=None, description="", children=None, **kwargs):
        self._value = value
        self.description = description
        self.children = list(children or [])
        self.kwargs = kwargs
        self.layout = kwargs.get("layout", _Layout())
        self._dom_classes = ()
        self._observers = []

    def add_class(self, name):
        self._dom_classes = tuple(dict.fromkeys((*self._dom_classes, name)))
        return self

    def remove_class(self, name):
        self._dom_classes = tuple(item for item in self._dom_classes if item != name)
        return self

    @property
    def value(self):
        return self._value

    @value.setter
    def value(self, value):
        self._value = value

    def observe(self, callback, names=None):
        self._observers.append((callback, names))

    def set_value(self, value):
        old = self.value
        self.value = value
        change = {"name": "value", "old": old, "new": value, "owner": self}
        for callback, names in self._observers:
            if names in (None, "value") or (isinstance(names, (list, tuple, set)) and "value" in names):
                callback(change)


class _Button(_Widget):
    def __init__(self, description="", button_style="", disabled=False, **kwargs):
        super().__init__(description=description, button_style=button_style, disabled=disabled, **kwargs)
        self.disabled = disabled
        self._callbacks = []

    def on_click(self, callback):
        self._callbacks.append(callback)

    def click(self):
        if self.disabled:
            return
        for callback in self._callbacks:
            callback(self)


class _Output(_Widget):
    def clear_output(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False


class _Dropdown(_Widget):
    def __init__(self, options=None, value=None, description="", **kwargs):
        self.options = options or []
        super().__init__(value=value, description=description, options=options or [], **kwargs)

    @property
    def value(self):
        return self._value

    @value.setter
    def value(self, value):
        option_values = [option[1] if isinstance(option, tuple) else option for option in self.options]
        if value is not None and value not in option_values:
            raise ValueError(f"{value!r} not in array")
        self._value = value


class _Combobox(_Dropdown):
    pass


class _Accordion(_Widget):
    def __init__(self, children=None, selected_index=None, **kwargs):
        super().__init__(children=children, **kwargs)
        self.selected_index = selected_index
        self.titles = {}

    def set_title(self, index, title):
        self.titles[index] = title


class FakeWidgets(types.SimpleNamespace):
    def __init__(self):
        super().__init__(
            HTML=lambda value="", **kwargs: _Widget(value=value, **kwargs),
            Label=lambda value="", **kwargs: _Widget(value=value, **kwargs),
            VBox=lambda children=None, **kwargs: _Widget(children=children, **kwargs),
            HBox=lambda children=None, **kwargs: _Widget(children=children, **kwargs),
            Button=_Button,
            FloatText=lambda value=0.0, description="", **kwargs: _Widget(
                value=value, description=description, **kwargs
            ),
            IntText=lambda value=0, description="", **kwargs: _Widget(
                value=value, description=description, **kwargs
            ),
            Text=lambda value="", description="", **kwargs: _Widget(
                value=value, description=description, **kwargs
            ),
            Checkbox=lambda value=False, description="", **kwargs: _Widget(
                value=value, description=description, **kwargs
            ),
            Dropdown=_Dropdown,
            Combobox=_Combobox,
            Output=_Output,
            Accordion=_Accordion,
            Layout=lambda **kwargs: _Layout(kwargs),
        )


def _dubbel(v):
    return 2 * v["a"]


class TestPanel(unittest.TestCase):
    def setUp(self):
        self._old_ipywidgets = sys.modules.get("ipywidgets")
        sys.modules["ipywidgets"] = FakeWidgets()
        self._old_cwd = os.getcwd()
        self._tmpdir = tempfile.TemporaryDirectory()
        os.chdir(self._tmpdir.name)
        from an_print import Panel

        Panel._LAST_VALUES.clear()
        Panel._LAST_BY_FUNCTION.clear()
        Panel._STATE_FILE = None

    def tearDown(self):
        from an_print import Panel

        Panel._LAST_VALUES.clear()
        Panel._LAST_BY_FUNCTION.clear()
        Panel._STATE_FILE = None
        os.chdir(self._old_cwd)
        self._tmpdir.cleanup()
        if self._old_ipywidgets is None:
            sys.modules.pop("ipywidgets", None)
        else:
            sys.modules["ipywidgets"] = self._old_ipywidgets

    def _label_text(self, field_row):
        control = field_row.children[0]
        return re.sub("<[^>]+>", "", control.value) if isinstance(control.value, str) else control.description

    def _field_rows(self, panel):
        return panel._scalar_field_groups[0]["box"].children

    def test_beraknat_och_fast_falt(self):
        from an_print import Panel

        def funktion(px):
            return {}

        funktion.panel_schema = {"px": ["a", "b", "c"], "fields": [
            {"name": "a", "type": "int", "default": 1, "continuous_update": True},
            {"name": "b", "type": "float", "default": 0,
             "computed": {"calculator": f"{__name__}:_dubbel", "fields": ["a"]}},
            {"name": "c", "type": "float", "default": 100, "readonly": True},
        ]}
        panel = Panel(funktion)
        w = panel._field_widgets
        self.assertTrue(w["b"].disabled and w["c"].disabled)
        self.assertTrue(w["a"].kwargs["continuous_update"])
        self.assertEqual(w["b"].value, 2)
        w["a"].set_value(3)
        self.assertEqual(w["b"].value, 6)
        panel._apply_values({"a": 4, "b": 77, "c": 70})
        self.assertEqual(panel.to_px(), [4, 8, 100])

    def test_dynamisk_hjalptext(self):
        from an_print import Panel

        def funktion(px):
            return {}

        funktion.panel_schema = {"px": ["a"], "fields": [
            {"name": "a", "label": "Mått", "type": "float", "default": 1,
             "continuous_update": True, "help": "Mått",
             "help_check": {"validator": "builtins:bool", "fields": ["a"]}},
        ]}
        panel = Panel(funktion)
        record = panel._help_checks[0]
        record["validate"] = lambda v: (v["a"] >= 2, f'{v["a"]} <test>')
        control = panel._field_widgets["a"]
        self.assertTrue(control.kwargs["continuous_update"])
        control.set_value(1)
        self.assertIn("1 &lt;test&gt;", record["widget"].value)
        self.assertIn("anp-help-error", record["widget"]._dom_classes)
        control.set_value(2)
        self.assertIn("2 &lt;test&gt;", record["widget"].value)
        self.assertNotIn("anp-help-error", record["widget"]._dom_classes)

    def test_tooltip_pa_etikett(self):
        from an_print import Panel

        def funktion(px):
            return {}

        funktion.panel_schema = {"px": ["a", "b"], "fields": [
            {"name": "a", "label": "Area", "type": "float", "default": 1,
             "tooltip": 'Välj "a" < 10\nSe snittet.', "tooltip_svg": "<svg><title>Snitt</title></svg>"},
            {"name": "b", "type": "float", "default": 2},
        ]}
        panel = Panel(funktion)
        a, b = self._field_rows(panel)
        self.assertIn('role="tooltip"', a.children[0].value)
        self.assertIn("<svg><title>Snitt</title></svg>", a.children[0].value)
        self.assertIn('tabindex="0"', a.children[0].value)
        self.assertIn('Välj &quot;a&quot; &lt; 10\nSe snittet.', a.children[0].value)
        self.assertNotIn("anp-hint", b.children[0].value)
        self.assertEqual(panel.to_px(), [1, 2])

    def test_bygger_px_for_allmanna_barighetsekvationen(self):
        from an_calcs.geo import allmanna_barighetsekvationen
        from an_print import Panel

        panel = Panel(allmanna_barighetsekvationen)

        self.assertEqual(len(panel.to_px()), 25)
        self.assertEqual(panel.to_px()[0], 1.4)
        self.assertEqual(panel.to_px()[2], 1)

        panel._field_widgets["lang"].value = 0
        self.assertEqual(panel.to_px()[2], 0)

    def test_tabellfalt_bygger_parallella_listor(self):
        from an_calcs.geo import sattning
        from an_print import Panel

        panel = Panel(sattning)
        px = panel.to_px()

        self.assertEqual(px[0], "PS")
        self.assertEqual(px[2], [1.0, 1.0])
        self.assertEqual(px[3], [10.0, 15.0])
        self.assertEqual(px[4], [1.0, 1.0])

    def _panel_med_faltregler(self, key=None):
        from an_print import Panel

        def funktion(px):
            return {}

        funktion.panel_schema = {
            "px": ["typ", "by", "F", "t"],
            "groups": {"Inställningar": {"collapsed": True}},
            "fields": [
                {"name": "typ", "type": "choice", "default": "PS", "options": [
                    {"label": "PS", "value": "PS"}, {"label": "VS", "value": "VS"}]},
                {"name": "by", "type": "float", "default": 2.7,
                 "fixed_if": {"field": "typ", "equals": "VS", "value": 1.0}},
                {"name": "F", "type": "float", "label": "Kraft", "unit": "kN", "default": 100,
                 "presentation_if": {"field": "typ", "equals": "VS", "label": "Linjelast", "unit": "kN/m"}},
                {"name": "t", "type": "float", "default": 0.1, "group": "Inställningar"},
            ],
        }
        return Panel(funktion, key=key)

    def test_lasttyp_laser_falt_och_aterstaller_tidigare_varde(self):
        panel = self._panel_med_faltregler()
        panel._field_widgets["by"].set_value(4.2)
        panel._field_widgets["typ"].set_value("VS")
        self.assertTrue(panel._field_widgets["by"].disabled)
        self.assertEqual(panel.to_px(), ["VS", 1.0, 100, 0.1])
        self.assertEqual(self._label_text(panel._field_rows["F"]), "Linjelast")
        self.assertIn(panel._field_rows["by"], [row for group in panel._scalar_field_groups for row in group["box"].children])
        # Även en programmatisk ändring av det låsta fältet normaliseras.
        panel._field_widgets["by"].value = 99
        self.assertEqual(panel.to_px()[1], 1.0)
        panel._field_widgets["typ"].set_value("PS")
        self.assertFalse(panel._field_widgets["by"].disabled)
        self.assertEqual(panel.to_px()[1], 4.2)
        self.assertEqual(self._label_text(panel._field_rows["F"]), "Kraft")
        self.assertEqual(panel.schema["fields"][2]["unit"], "kN")

    def test_faltgrupp_ar_utfallbar_och_ingangsvardet_finns_i_px(self):
        panel = self._panel_med_faltregler()
        group = panel._sections["Inställningar"]
        self.assertIsInstance(group, _Accordion)
        self.assertIsNone(group.selected_index)
        self.assertEqual(group.titles[0], "Inställningar")
        panel._field_widgets["t"].set_value(0.05)
        self.assertEqual(panel.to_px()[-1], 0.05)

    def test_last_falt_bevarar_fritt_varde_vid_omladdning_och_fallbyte(self):
        from an_print import Panel

        panel = self._panel_med_faltregler(key="A")
        panel._field_widgets["by"].set_value(4.2)
        panel._field_widgets["typ"].set_value("VS")
        panel._save_last_values()
        Panel._LAST_VALUES.clear()
        Panel._LAST_BY_FUNCTION.clear()
        loaded = self._panel_med_faltregler(key="A")
        self.assertTrue(loaded._field_widgets["by"].disabled)
        self.assertEqual(loaded.to_px()[1], 1)
        loaded._field_widgets["typ"].set_value("PS")
        self.assertEqual(loaded.to_px()[1], 4.2)
        saved_a = panel._collect_values()
        loaded._apply_values({"typ": "PS", "by": 6.0, "F": 200, "t": 0.2})
        self.assertFalse(loaded._field_widgets["by"].disabled)
        self.assertEqual(loaded.to_px(), ["PS", 6.0, 200, 0.2])
        loaded._apply_values(saved_a)
        self.assertTrue(loaded._field_widgets["by"].disabled)
        loaded._field_widgets["typ"].set_value("PS")
        self.assertEqual(loaded.to_px()[1], 4.2)

    def test_calculate_sparar_resultat_och_anropar_calcblock(self):
        import an_print.calcblock as calcblock_module
        from an_print import Panel

        calls = []

        def funktion(px):
            return {
                "metodbeskrivning": {"title": "MB", "items": []},
                "indata": {"title": "ID", "items": []},
                "delresultat": {"title": "DR", "items": []},
                "slutresultat": {"title": "SR", "items": []},
                "ekvationer": {"title": "EKV", "items": []},
            }

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a", "flag", "val"],
            "fields": [
                {"name": "a", "type": "float", "default": 2.0},
                {"name": "flag", "type": "bool", "default": True},
                {
                    "name": "val",
                    "type": "choice",
                    "default": "x",
                    "options": [{"label": "X", "value": "x"}],
                },
            ],
        }

        class FakeCalcBlock:
            def __init__(self, details):
                self.details = details

            def MB(self, **kwargs):
                calls.append(("MB", kwargs))

            def ID(self, **kwargs):
                calls.append(("ID", kwargs))

            def DR(self, **kwargs):
                calls.append(("DR", kwargs))

            def EKV(self, **kwargs):
                calls.append(("EKV", kwargs))

            def SR(self, **kwargs):
                calls.append(("SR", kwargs))

        original = calcblock_module.CalcBlock
        calcblock_module.CalcBlock = FakeCalcBlock
        try:
            panel = Panel(funktion)
            details = panel.calculate()
        finally:
            calcblock_module.CalcBlock = original

        self.assertEqual(panel.px, [2.0, True, "x"])
        self.assertIs(panel.details, details)
        self.assertIsInstance(panel.cb, FakeCalcBlock)
        self.assertEqual([name for name, _kwargs in calls], ["MB", "ID", "DR", "EKV", "SR"])
        self.assertEqual(calls[1][1], {"visa": True, "etikett": True, "rader": 15})
        self.assertEqual(calls[3][1], {"visa": False, "etikett": True, "rader": 15})

    def test_scalarfalt_laggs_ut_i_schemaordning_med_flexibel_bredd(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a", "b", "c", "d", "e"],
            "fields": [
                {"name": "a", "type": "float", "label": "A", "default": 1.0},
                {"name": "b", "type": "float", "label": "B", "default": 2.0},
                {"name": "c", "type": "float", "label": "C", "default": 3.0},
                {"name": "d", "type": "float", "label": "D", "default": 4.0},
                {"name": "e", "type": "float", "label": "E", "default": 5.0},
            ],
        }

        panel = Panel(funktion)
        field_rows = self._field_rows(panel)
        self.assertEqual([self._label_text(row) for row in field_rows], ["A", "B", "C", "D", "E"])
        self.assertEqual(panel.to_px(), [1.0, 2.0, 3.0, 4.0, 5.0])
        self.assertEqual(panel._field_widgets["a"].description, "A")
        self.assertEqual(panel._field_widgets["a"].layout.get("width"), "100%")

    def test_visible_if_styr_faltrad(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["direkt", "last", "M_Ed"],
            "fields": [
                {"name": "direkt", "type": "bool", "label": "Direkt", "default": False},
                {"name": "last", "type": "float", "label": "Last", "default": 1.0, "visible_if": {"field": "direkt", "equals": False}},
                {"name": "M_Ed", "type": "float", "label": "Moment", "default": 2.0, "visible_if": {"field": "direkt", "equals": True}},
            ],
        }

        panel = Panel(funktion)

        self.assertEqual(panel._field_widgets["direkt"].kwargs.get("indent"), False)
        self.assertEqual(panel._field_widgets["direkt"].layout.get("width"), "100%")
        field_rows = self._field_rows(panel)
        row_labels = [self._label_text(row) for row in field_rows]
        self.assertEqual(row_labels, ["Direkt", "Last"])

        panel._field_widgets["direkt"].set_value(True)

        field_rows = self._field_rows(panel)
        row_labels = [self._label_text(row) for row in field_rows]
        self.assertEqual(row_labels, ["Direkt", "Moment"])

    def test_visible_if_all_kraver_alla_villkor_och_observerar_alla_falt(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["typ", "manuell", "varde"],
            "fields": [
                {
                    "name": "typ",
                    "type": "choice",
                    "label": "Typ",
                    "default": "a",
                    "options": [{"label": "A", "value": "a"}, {"label": "B", "value": "b"}],
                },
                {"name": "manuell", "type": "bool", "label": "Manuell", "default": False, "visible_if": {"field": "typ", "equals": "a"}},
                {
                    "name": "varde",
                    "type": "float",
                    "label": "Värde",
                    "default": 1.0,
                    "visible_if": {
                        "all": [
                            {"field": "typ", "equals": "a"},
                            {"field": "manuell", "equals": True},
                        ]
                    },
                },
            ],
        }

        panel = Panel(funktion)

        field_rows = self._field_rows(panel)
        row_labels = [self._label_text(row) for row in field_rows]
        self.assertEqual(row_labels, ["Typ", "Manuell"])

        panel._field_widgets["manuell"].set_value(True)
        field_rows = self._field_rows(panel)
        row_labels = [self._label_text(row) for row in field_rows]
        self.assertEqual(row_labels, ["Typ", "Manuell", "Värde"])

        panel._field_widgets["typ"].set_value("b")
        field_rows = self._field_rows(panel)
        row_labels = [self._label_text(row) for row in field_rows]
        self.assertEqual(row_labels, ["Typ"])

    def test_tom_symbol_visar_inte_faltnamn(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["flag"],
            "fields": [
                {"name": "flag", "type": "bool", "label": "Flagga", "symbol": "", "default": True},
            ],
        }

        panel = Panel(funktion)
        field_row = self._field_rows(panel)[0]

        self.assertEqual(len(field_row.children), 1)
        self.assertEqual(field_row.children[0].description, "Flagga")

    def test_funktion_utan_schema_ger_tydligt_fel(self):
        from an_print import Panel

        def funktion(px):
            return px

        with self.assertRaisesRegex(ValueError, "saknar panel_schema"):
            Panel(funktion)

    def test_ny_panel_arver_senaste_varden_for_samma_funktion(self):
        import an_print.calcblock as calcblock_module
        from an_print import Panel

        Panel._LAST_VALUES.clear()

        def funktion(px):
            return {
                "metodbeskrivning": {"title": "MB", "items": []},
                "indata": {"title": "ID", "items": []},
                "delresultat": {"title": "DR", "items": []},
                "slutresultat": {"title": "SR", "items": []},
                "ekvationer": {"title": "EKV", "items": []},
            }

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        class FakeCalcBlock:
            def __init__(self, details):
                self.details = details

            def MB(self, **kwargs):
                pass

            def ID(self, **kwargs):
                pass

            def DR(self, **kwargs):
                pass

            def EKV(self, **kwargs):
                pass

            def SR(self, **kwargs):
                pass

        original = calcblock_module.CalcBlock
        calcblock_module.CalcBlock = FakeCalcBlock
        try:
            panel = Panel(funktion)
            panel._field_widgets["a"].value = 9.0
            panel.calculate()
            panel._case_name_input.set_value("fall_1")
            panel._case_save_button.click()

            panel2 = Panel(funktion)
        finally:
            calcblock_module.CalcBlock = original
            Panel._LAST_VALUES.clear()
            Panel._LAST_BY_FUNCTION.clear()

        self.assertEqual(panel2._field_widgets["a"].value, 9.0)

    def test_migrera_sparade_varden_vid_inlasning(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {"px": ["a"], "fields": [
            {"name": "a", "type": "float", "default": 2.0}]}
        funktion.panel_migrate_values = lambda v: {"a": v.pop("old")} if "old" in v else v
        panel = Panel(funktion)
        Panel._LAST_VALUES[panel._last_key] = {"old": 17}
        self.assertEqual(Panel(funktion).to_px(), [17])
        self.assertEqual(Panel._LAST_VALUES[panel._last_key], {"old": 17})

    def test_key_separerar_state_for_samma_funktion(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        panel_a = Panel(funktion, key="fall_a")
        panel_a._field_widgets["a"].set_value(10.0)
        panel_a._case_save_button.click()
        panel_b = Panel(funktion, key="fall_b")
        panel_b._field_widgets["a"].set_value(20.0)
        panel_b._case_save_button.click()
        Panel._LAST_VALUES.clear()
        Panel._LAST_BY_FUNCTION.clear()

        self.assertEqual(Panel(funktion, key="fall_a")._field_widgets["a"].value, 10.0)
        self.assertEqual(Panel(funktion, key="fall_b")._field_widgets["a"].value, 20.0)

    def test_ny_key_startar_fran_senaste_panel_for_samma_funktion(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        panel_a = Panel(funktion, key="fall_a")
        panel_a._field_widgets["a"].set_value(10.0)
        panel_a._case_save_button.click()

        panel_b = Panel(funktion, key="fall_b")

        self.assertEqual(panel_b._field_widgets["a"].value, 10.0)

    def test_befintlig_key_vinner_over_senaste_panel_for_samma_funktion(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        panel_a = Panel(funktion, key="fall_a")
        panel_a._field_widgets["a"].set_value(10.0)
        panel_a._case_save_button.click()
        panel_b = Panel(funktion, key="fall_b")
        panel_b._field_widgets["a"].set_value(20.0)
        panel_b._case_save_button.click()

        panel_a_again = Panel(funktion, key="fall_a")

        self.assertEqual(panel_a_again._field_widgets["a"].value, 10.0)

    def test_ny_key_startar_fran_senaste_panel_efter_kernel_restart(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        panel_a = Panel(funktion, key="fall_a")
        panel_a._field_widgets["a"].set_value(10.0)
        panel_a._case_save_button.click()
        Panel._LAST_VALUES.clear()
        Panel._LAST_BY_FUNCTION.clear()

        panel_b = Panel(funktion, key="fall_b")

        self.assertEqual(panel_b._field_widgets["a"].value, 10.0)

    def test_utan_key_ar_bakatkompatibelt_och_deler_state_per_funktion(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        panel = Panel(funktion)
        panel._field_widgets["a"].set_value(12.0)
        panel._case_name_input.set_value("B1")
        panel._case_save_button.click()
        Panel._LAST_VALUES.clear()
        Panel._LAST_BY_FUNCTION.clear()

        self.assertEqual(Panel(funktion)._field_widgets["a"].value, 12.0)
        self.assertEqual(Panel(funktion)._case_combo.value, "-")

    def test_configure_state_file_styr_filnamn(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        Panel.configure_state_file("projekt.panel_state.json")
        panel = Panel(funktion)
        panel._field_widgets["a"].set_value(13.0)
        panel._case_name_input.set_value("B1")
        panel._case_save_button.click()

        self.assertTrue((pathlib.Path.cwd() / "projekt.panel_state.json").exists())
        self.assertFalse((pathlib.Path.cwd() / ".an_print_panel_state.json").exists())

        Panel._LAST_VALUES.clear()
        Panel._LAST_BY_FUNCTION.clear()
        self.assertEqual(Panel(funktion)._field_widgets["a"].value, 13.0)

    def test_state_file_i_panel_gar_fore_global_konfiguration(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        Panel.configure_state_file("global.panel_state.json")
        panel = Panel(funktion, state_file="lokal.panel_state.json")
        panel._field_widgets["a"].set_value(14.0)
        panel._case_name_input.set_value("B1")
        panel._case_save_button.click()

        self.assertTrue((pathlib.Path.cwd() / "lokal.panel_state.json").exists())
        self.assertFalse((pathlib.Path.cwd() / "global.panel_state.json").exists())

        Panel._LAST_VALUES.clear()
        Panel._LAST_BY_FUNCTION.clear()
        self.assertEqual(
            Panel(funktion, state_file="lokal.panel_state.json")._field_widgets["a"].value,
            14.0,
        )

    def test_spara_skriver_till_disk_utan_berakning(self):
        from an_print import Panel

        Panel._LAST_VALUES.clear()
        Panel._LAST_BY_FUNCTION.clear()

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        panel = Panel(funktion)
        panel._field_widgets["a"].set_value(11.0)
        panel._case_name_input.set_value("B1")
        panel._case_save_button.click()
        Panel._LAST_VALUES.clear()

        panel2 = Panel(funktion)

        self.assertEqual(panel2._field_widgets["a"].value, 11.0)

    def test_spara_med_nytt_fallnamn_skapar_key_fran_aktuella_varden(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        panel = Panel(funktion)
        panel._field_widgets["a"].set_value(21.0)
        self.assertTrue(panel._case_save_button.disabled)
        panel._case_name_input.set_value("B1")
        self.assertFalse(panel._case_save_button.disabled)
        panel._case_save_button.click()

        self.assertEqual(panel.key, "B1")
        self.assertEqual(panel._case_combo.options, ["-", "B1"])
        self.assertEqual(panel._case_combo.value, "B1")
        self.assertEqual(panel._case_name_input.value, "")
        self.assertEqual(Panel(funktion, key="B1")._field_widgets["a"].value, 21.0)

    def test_val_i_dropdown_laddar_befintligt_fall_for_samma_funktion(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        panel_a = Panel(funktion, key="B1")
        panel_a._field_widgets["a"].set_value(21.0)
        panel_a._case_save_button.click()
        panel_b = Panel(funktion, key="B2")
        panel_b._field_widgets["a"].set_value(22.0)
        panel_b._case_save_button.click()

        panel = Panel(funktion)
        panel._case_combo.set_value("B1")

        self.assertEqual(panel._field_widgets["a"].value, 21.0)
        self.assertEqual(panel.key, "B1")
        self.assertEqual(panel._case_name_input.value, "")

    def test_ny_panel_visar_minus_som_aktivt_grundfall(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        panel = Panel(funktion)

        self.assertEqual(panel._case_combo.value, "-")
        self.assertEqual(panel._case_combo.options, ["-"])
        self.assertTrue(panel._case_save_button.disabled)
        self.assertTrue(panel._case_rename_button.disabled)
        self.assertTrue(panel._case_delete_button.disabled)
        self.assertTrue(panel._case_reset_button.disabled)
        self.assertIn("disabled", panel._case_copy_key_html.value)
        self.assertIn("Kopiera Key", panel._case_copy_key_html.value)

    def test_dropdown_visar_minus_forst_och_fall_alfabetiskt(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        panel = Panel(funktion)
        panel._field_widgets["a"].set_value(1.0)
        panel._case_name_input.set_value("B2")
        panel._case_save_button.click()
        panel._field_widgets["a"].set_value(2.0)
        panel._case_name_input.set_value("A1")
        panel._case_save_button.click()

        self.assertEqual(panel._case_combo.options, ["-", "A1", "B2"])

    def test_kopiera_key_knapp_innehaller_aktiv_key(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        panel = Panel(funktion, key="B1")
        button_html = html.unescape(panel._case_copy_key_html.value)

        self.assertNotIn("<button type='button' class='an-print-copy-key-button' disabled", button_html)
        self.assertIn("navigator.clipboard.writeText", button_html)
        from an_print._panel_style import PANEL_CSS
        self.assertIn(".anp-panel .an-print-copy-key-button:active", PANEL_CSS)
        self.assertIn("an-print-copy-key-clicked", button_html)
        self.assertIn("setTimeout", button_html)
        self.assertIn('key=\\"B1\\"', button_html)
        self.assertNotIn("Kopierat", button_html)
        self.assertNotIn("Kunde inte kopiera", button_html)

    def test_kopiera_key_knapp_uppdateras_vid_dropdownbyte(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        panel_a = Panel(funktion, key="B1")
        panel_a._case_save_button.click()
        panel_b = Panel(funktion, key="B2")
        panel_b._case_save_button.click()

        panel = Panel(funktion)
        panel._case_combo.set_value("B2")
        button_html = html.unescape(panel._case_copy_key_html.value)

        self.assertIn('key=\\"B2\\"', button_html)

    def test_kopiera_key_knapp_js_escapar_key(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        key = 'A"\\B'
        panel = Panel(funktion, key=key)
        button_html = html.unescape(panel._case_copy_key_html.value)
        expected = json.dumps(f'key="{key}"', ensure_ascii=False)

        self.assertIn(f"navigator.clipboard.writeText({expected})", button_html)

    def test_spara_till_aktivt_fall_nar_textfalt_ar_tomt(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        panel = Panel(funktion, key="B1")
        panel._field_widgets["a"].set_value(31.0)
        panel._case_save_button.click()
        panel._field_widgets["a"].set_value(32.0)
        panel._case_save_button.click()

        self.assertEqual(Panel(funktion, key="B1")._field_widgets["a"].value, 32.0)

    def test_aterstall_laddar_senast_sparade_varden_for_aktivt_fall(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        panel = Panel(funktion, key="B1")
        panel._field_widgets["a"].set_value(41.0)
        panel._block_widgets["DR"]["rader"].set_value(12)
        panel._case_save_button.click()
        panel._field_widgets["a"].set_value(99.0)
        panel._block_widgets["DR"]["rader"].set_value(7)
        panel._case_reset_button.click()

        self.assertEqual(panel._field_widgets["a"].value, 41.0)
        self.assertEqual(panel._block_widgets["DR"]["rader"].value, 12)

    def test_byt_namn_flyttar_state_utan_att_tappa_varden(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        panel = Panel(funktion, key="B1")
        panel._field_widgets["a"].set_value(31.0)
        panel._case_save_button.click()
        panel._case_name_input.set_value("3.3 - B1")
        panel._case_rename_button.click()

        state = json.loads((pathlib.Path.cwd() / ".an_print_panel_state.json").read_text())
        self.assertNotIn(f"{panel._base_key}:B1", state)
        self.assertIn(f"{panel._base_key}:3.3 - B1", state)
        self.assertEqual(panel.key, "3.3 - B1")
        self.assertEqual(Panel(funktion, key="3.3 - B1")._field_widgets["a"].value, 31.0)

    def test_ta_bort_tar_bort_aktivt_fall(self):
        from an_print import Panel

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        panel = Panel(funktion, key="B1")
        panel._field_widgets["a"].set_value(41.0)
        panel._case_save_button.click()
        panel._case_delete_button.click()

        state = json.loads((pathlib.Path.cwd() / ".an_print_panel_state.json").read_text())
        self.assertNotIn(f"{panel._base_key}:B1", state)
        self.assertEqual(panel._case_combo.options, ["-"])
        self.assertEqual(panel._case_combo.value, "-")
        self.assertEqual(panel._field_widgets["a"].value, 2.0)

    def test_berakna_uppdatera_skriver_inte_panelstate(self):
        import an_print.calcblock as calcblock_module
        from an_print import Panel

        def funktion(px):
            return {
                "metodbeskrivning": {"title": "MB", "items": []},
                "indata": {"title": "ID", "items": []},
                "delresultat": {"title": "DR", "items": []},
                "slutresultat": {"title": "SR", "items": []},
                "ekvationer": {"title": "EKV", "items": []},
            }

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        class FakeCalcBlock:
            def __init__(self, details):
                self.details = details

            def MB(self, **kwargs):
                pass

            def ID(self, **kwargs):
                pass

            def DR(self, **kwargs):
                pass

            def EKV(self, **kwargs):
                pass

            def SR(self, **kwargs):
                pass

        original = calcblock_module.CalcBlock
        calcblock_module.CalcBlock = FakeCalcBlock
        try:
            panel = Panel(funktion, key="B1")
            panel._field_widgets["a"].set_value(51.0)
            panel.calculate()
        finally:
            calcblock_module.CalcBlock = original

        self.assertFalse((pathlib.Path.cwd() / ".an_print_panel_state.json").exists())

    def test_redovisningsinstallningar_sparas_till_disk(self):
        from an_print import Panel

        Panel._LAST_VALUES.clear()

        def funktion(px):
            return px

        funktion.panel_schema = {
            "title": "Test",
            "px": ["a"],
            "fields": [{"name": "a", "type": "float", "default": 2.0}],
        }

        panel = Panel(funktion)
        panel._block_widgets["DR"]["rader"].set_value(12)
        panel._block_widgets["EKV"]["visa"].set_value(True)
        panel._block_widgets["SR"]["etikett"].set_value(False)
        panel._case_name_input.set_value("B1")
        panel._case_save_button.click()
        Panel._LAST_VALUES.clear()

        panel2 = Panel(funktion)

        self.assertEqual(panel2._block_widgets["DR"]["rader"].value, 12)
        self.assertEqual(panel2._block_widgets["EKV"]["visa"].value, True)
        self.assertEqual(panel2._block_widgets["SR"]["etikett"].value, False)

    def test_ny_panel_arver_senaste_tabellrader(self):
        import an_print.calcblock as calcblock_module
        from an_calcs.geo import sattning
        from an_print import Panel

        Panel._LAST_VALUES.clear()

        class FakeCalcBlock:
            def __init__(self, details):
                self.details = details

            def MB(self, **kwargs):
                pass

            def ID(self, **kwargs):
                pass

            def DR(self, **kwargs):
                pass

            def EKV(self, **kwargs):
                pass

            def SR(self, **kwargs):
                pass

        original = calcblock_module.CalcBlock
        calcblock_module.CalcBlock = FakeCalcBlock
        try:
            panel = Panel(sattning)
            table = panel._table_widgets["jordlager"]
            table.rows[0]["controls"]["dz"].value = 2.5
            panel.calculate()
            panel._case_name_input.set_value("B1")
            panel._case_save_button.click()

            panel2 = Panel(sattning)
        finally:
            calcblock_module.CalcBlock = original
            Panel._LAST_VALUES.clear()
            Panel._LAST_BY_FUNCTION.clear()

        self.assertEqual(panel2._table_widgets["jordlager"].rows[0]["controls"]["dz"].value, 2.5)


if __name__ == "__main__":
    unittest.main()
