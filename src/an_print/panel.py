import base64
import html
from importlib import import_module
from importlib.resources import files
import json
from pathlib import Path

from ._panel_style import PANEL_CSS


def _styled(widget, *classes):
    for name in classes:
        widget.add_class(name)
    return widget


class Panel:
    """
    Notebookpanel for berakningsfunktioner med ett ``panel_schema``.

    Klassen ar en tunn orkestrerare: den bygger widgets fran schema, skapar
    ``px``, kor berakningsfunktionen och styr CalcBlock-redovisning.

    Grundanvandning i notebook:

    ```python
    from an_calcs.geo import allmanna_barighetsekvationen
    from an_print import Panel

    panel = Panel(allmanna_barighetsekvationen)
    panel
    ```

    Om samma notebook innehaller flera paneler for samma berakningsfunktion
    ska ``key`` anvandas for att spara separata indata:

    ```python
    Panel(allmanna_barighetsekvationen, key="krysskran_10x10_barighet")
    Panel(allmanna_barighetsekvationen, key="krysskran_6x6_barighet")
    ```

    Nar en panel skapas laddas startvarden i denna ordning:

    1. sparade varden for exakt samma funktion och ``key``
    2. senaste sparade panel for samma funktion i samma state-fil
    3. defaultvarden fran ``panel_schema``

    Det gor att ett nytt berakningsfall kan starta som kopia av foregaende
    panel for samma funktion, men far egen state nar anvandaren sparar.

    Avsnittet Beräkningsfall innehåller en vallista och knapparna ``Spara``,
    ``Byt namn`` och ``Ta bort``. Skriv ett nytt fallnamn och klicka
    ``Spara`` for att skapa ett nytt sparat fall fran aktuella indata.
    Välj ett befintligt fall i listan för att ladda det. ``Byt namn``
    flyttar aktivt fall till det namn som står i fältet Namn.

    Faltvarden sparas i en JSON-fil nar anvandaren klickar ``Spara``.
    ``Berakna / uppdatera`` kor berakningen och renderar redovisning utan att
    skriva panelstate. Default ar ``.an_print_panel_state.json`` i
    aktuell arbetsmapp. For en notebook eller ett projekt kan en egen
    state-fil valjas en gang hogst upp:

    ```python
    Panel.configure_state_file("26022_smalandsvillan.panel_state.json")
    ```

    Prioritet for state-fil ar:

    1. ``state_file`` direkt i ``Panel(...)``
    2. fil satt via ``Panel.configure_state_file(...)``
    3. default ``.an_print_panel_state.json``

    Parametrar:
        funktion:
            Berakningsfunktion med ett ``panel_schema``-attribut.

        key:
            Frivillig nyckel for att skilja flera paneler for samma funktion.
            Utan key delar alla paneler for samma funktion sparade varden.

        state_file:
            Frivillig filvag for just denna panel. Gar fore global
            ``configure_state_file``.
    """

    DEFAULT_BLOCKS = {
        "MB": {"visa": False},
        "ID": {"visa": True, "etikett": True, "rader": 15},
        "DR": {"visa": True, "etikett": True, "rader": 30},
        "EKV": {"visa": False, "etikett": True, "rader": 15},
        "SR": {"visa": True, "etikett": True, "rader": 6},
    }
    BLOCK_LABELS = {
        "MB": "MB - Metodbeskrivning",
        "ID": "ID - Indata",
        "DR": "DR - Delresultat",
        "EKV": "EKV - Ekvationer",
        "SR": "SR - Slutresultat",
    }
    _LAST_VALUES = {}
    _LAST_BY_FUNCTION = {}
    STATE_FILENAME = ".an_print_panel_state.json"
    STATE_META_KEY = "__an_print_panel_meta__"
    _STATE_FILE = None

    def __init__(self, funktion, key=None, state_file=None):
        schema = getattr(funktion, "panel_schema", None)
        if schema is None:
            namn = getattr(funktion, "__name__", repr(funktion))
            raise ValueError(f"{namn} saknar panel_schema.")

        self.funktion = funktion
        self.schema = schema
        self.key = key
        self.state_file = state_file
        self.px = None
        self.details = None
        self.cb = None
        self._base_key = self._make_base_key(funktion)
        self._case_key = "" if key is None else str(key)
        self._last_key = self._initial_state_key(key)
        self._initial_values = self._load_initial_values()
        self._preserved_values = self._preserved_state(self._initial_values)
        self._suspend_case_observer = False

        self._widgets = self._load_widgets()
        self._field_widgets = {}
        self._field_rows = {}
        self._scalar_field_groups = []
        self._sections = {}
        self._section_records = []
        self._figure_records = []
        self._help_checks = []
        self._summaries = []
        self._fixed_values = {}
        self._refreshing_field_rules = False
        self._table_widgets = {}
        self._block_widgets = {}
        self._case_combo = None
        self._case_name_input = None
        self._case_save_button = None
        self._case_rename_button = None
        self._case_delete_button = None
        self._case_reset_button = None
        self._case_copy_key_html = None
        self._case_status = None
        self._style = {"description_width": "0px"}
        self._input_layout = self._widgets.Layout(width="100%", min_width="0")
        self.widget = self._build_widget()
        self._attach_autosave_observers()

    @classmethod
    def configure_state_file(cls, state_file):
        """
        Valjer defaultfil for panelstate i aktuell Python-session.

        Anropas typiskt en gang hogst upp i en notebook:

        ```python
        from an_print import Panel

        Panel.configure_state_file("26022_smalandsvillan.panel_state.json")
        ```

        Alla efterfoljande ``Panel(...)`` utan eget ``state_file`` anvander
        denna fil. Relativa sokvagar tolkas relativt ``Path.cwd()``.

        Om flera notebooks delar samma kernel galler senast anropad
        ``configure_state_file`` for den kernel-sessionen.
        """
        cls._STATE_FILE = state_file

    def _make_base_key(self, funktion):
        module = getattr(funktion, "__module__", "")
        name = getattr(funktion, "__name__", repr(funktion))
        return f"{module}.{name}"

    def _make_last_key(self, funktion, key=None):
        base = self._make_base_key(funktion)
        if key is None:
            return base
        return f"{base}:{key}"

    def _initial_state_key(self, key):
        if key is not None:
            return self._make_last_key(self.funktion, key)
        return self._base_key

    def _state_path(self):
        state_file = self.state_file or self._STATE_FILE or self.STATE_FILENAME
        path = Path(state_file)
        if path.is_absolute():
            return path
        return Path.cwd() / path

    def _load_initial_values(self):
        values = self._load_values_for_key(self._last_key)
        if not values:
            fallback_key = self._last_key_for_function()
            if fallback_key and fallback_key != self._last_key:
                values = self._load_values_for_key(fallback_key)
        return values

    def _load_values_for_key(self, key):
        values = {}
        values.update(self._read_persisted_values().get(key, {}))
        values.update(self._LAST_VALUES.get(key, {}))
        migrate = getattr(self.funktion, "panel_migrate_values", None)
        if values and migrate is not None:
            return migrate(values)
        return values

    def _last_key_for_function(self):
        if self._base_key in self._LAST_BY_FUNCTION:
            return self._LAST_BY_FUNCTION[self._base_key]
        state = self._read_persisted_values()
        return state.get(self.STATE_META_KEY, {}).get("last_by_function", {}).get(self._base_key)

    def _read_persisted_values(self):
        path = self._state_path()
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def _write_persisted_values(self):
        self._write_values_for_key(self._last_key, self._LAST_VALUES.get(self._last_key, {}))

    def _write_values_for_key(self, key, values):
        state = self._read_persisted_values()
        state[key] = values
        meta = state.setdefault(self.STATE_META_KEY, {})
        last_by_function = meta.setdefault("last_by_function", {})
        last_by_function[self._base_key] = key
        self._state_path().write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _write_state(self, state):
        self._state_path().write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _load_widgets(self):
        try:
            import ipywidgets as widgets
        except ModuleNotFoundError as exc:
            raise ModuleNotFoundError(
                "Panel kräver ipywidgets. Installera ipywidgets i notebookmiljön."
            ) from exc
        return widgets

    def _repr_mimebundle_(self, include=None, exclude=None):
        if hasattr(self.widget, "_repr_mimebundle_"):
            return self.widget._repr_mimebundle_(include=include, exclude=exclude)
        return None

    def _ipython_display_(self):
        try:
            from IPython.display import display
        except ModuleNotFoundError:
            return
        display(self.widget)

    def _build_widget(self):
        widgets = self._widgets
        title = self.schema.get("title") or getattr(self.funktion, "__name__", "Panel")
        header = self._build_header_box(title)
        self._fields_box = self._build_fields_box()
        blocks = self._build_blocks_box()
        self._button = _styled(widgets.Button(description="Beräkna / uppdatera"), "anp-calculate")
        self._button.on_click(self._on_calculate_clicked)
        footer = _styled(widgets.HBox([self._button, self._case_status]), "anp-footer")
        self._form = _styled(widgets.VBox([header, self._fields_box, blocks, footer]), "anp-panel")
        if self._figure_records:
            self._form.add_class("anp-panel-illustrated")
        self._output = _styled(widgets.Output(), "anp-output")
        self._refresh_summaries()
        return _styled(widgets.VBox([
            _styled(widgets.HTML(PANEL_CSS), "anp-style"), self._form, self._output,
        ]), "anp-root")

    def _build_header_box(self, title):
        widgets = self._widgets
        self._case_copy_key_html = widgets.HTML("")
        self._case_status = _styled(widgets.HTML(""), "anp-case-status")
        heading = _styled(widgets.HTML(f"<h3>{html.escape(title)}</h3>"), "anp-title")
        return widgets.VBox([heading, self._build_case_box()])

    def _build_case_box(self):
        widgets = self._widgets
        active_case = self._case_display_from_state_key(self._last_key)
        options = self._case_options()
        if active_case not in options:
            options.append(active_case)
        self._case_combo = _styled(widgets.Dropdown(
            value=active_case, options=options, description="Fall", layout=self._input_layout,
        ), "anp-input")
        self._case_combo.observe(self._on_case_changed, names="value")
        self._case_name_input = _styled(widgets.Text(
            value="", description="Namn", placeholder="Namn på beräkningsfallet", layout=self._input_layout,
        ), "anp-input")
        self._case_name_input.observe(self._on_case_name_changed, names="value")
        self._case_save_button = widgets.Button(description="Spara")
        self._case_save_button.on_click(self._on_case_save_clicked)
        self._case_rename_button = widgets.Button(description="Byt namn")
        self._case_rename_button.on_click(self._on_case_rename_clicked)
        self._case_delete_button = widgets.Button(description="Ta bort")
        self._case_delete_button.on_click(self._on_case_delete_clicked)
        self._case_reset_button = widgets.Button(description="Återställ")
        self._case_reset_button.on_click(self._on_case_reset_clicked)
        fields = self._grid([
            self._field_row({"name": "fall", "label": "Fall", "symbol": ""}, self._case_combo),
            self._field_row({"name": "fallnamn", "label": "Namn", "symbol": ""}, self._case_name_input),
        ], 2)
        buttons = _styled(widgets.HBox([
            self._case_save_button, self._case_rename_button, self._case_delete_button,
            self._case_reset_button, self._case_copy_key_html,
        ]), "anp-actions")
        box = self._accordion("Beräkningsfall", widgets.VBox([fields, buttons]), collapsed=True,
                              summary=lambda: self._case_key or "Inget sparat fall")
        box.add_class("anp-cases")
        self._refresh_case_controls()
        return box

    def _case_key_from_state_key(self, state_key):
        prefix = f"{self._base_key}:"
        if state_key.startswith(prefix):
            return state_key[len(prefix):]
        return ""

    def _case_display(self, case_key):
        return "-" if not case_key else case_key

    def _display_to_case_key(self, display_value):
        case_key = "" if display_value is None else str(display_value).strip()
        if case_key == "-":
            return ""
        return case_key

    def _case_display_from_state_key(self, state_key):
        return self._case_display(self._case_key_from_state_key(state_key))

    def _state_key_for_case(self, case_key):
        case_key = self._display_to_case_key(case_key)
        if not case_key:
            return self._base_key
        return f"{self._base_key}:{case_key}"

    def _case_options(self):
        keys = set()
        state = self._read_persisted_values()
        prefix = f"{self._base_key}:"
        keys.add("")
        for source in (state, self._LAST_VALUES):
            for key in source:
                if key == self._base_key:
                    keys.add("")
                elif key.startswith(prefix):
                    keys.add(key[len(prefix):])
        named_keys = sorted(key for key in keys if key)
        return [self._case_display("")] + named_keys

    def _refresh_case_options(self):
        if self._case_combo is None:
            return
        self._case_combo.options = self._case_options()

    def _set_case_status(self, message):
        if self._case_status is not None:
            self._case_status.value = '<span role="status">' + html.escape(message) + '</span>'
        self._refresh_summaries()

    def _refresh_case_controls(self):
        active_is_base = not self._case_key
        name_value = "" if self._case_name_input is None else str(self._case_name_input.value).strip()
        if self._case_save_button is not None:
            self._case_save_button.disabled = active_is_base and not name_value
        if self._case_rename_button is not None:
            self._case_rename_button.disabled = active_is_base or not name_value
        if self._case_delete_button is not None:
            self._case_delete_button.disabled = active_is_base
        if self._case_reset_button is not None:
            self._case_reset_button.disabled = active_is_base
        self._refresh_copy_key_button()
        self._refresh_summaries()

    def _refresh_copy_key_button(self):
        if self._case_copy_key_html is None:
            return
        button_class = "an-print-copy-key-button"
        disabled_button = (
            f"<button type='button' class='{button_class}' disabled>"
            "Kopiera Key</button>"
        )
        if not self._case_key:
            self._case_copy_key_html.value = disabled_button
            return

        snippet = f'key="{self._case_key}"'
        js = (
            "this.classList.add('an-print-copy-key-clicked');"
            "setTimeout(() => this.classList.remove('an-print-copy-key-clicked'), 220);"
            f"navigator.clipboard.writeText({json.dumps(snippet, ensure_ascii=False)})"
            ".catch(() => {});"
        )
        self._case_copy_key_html.value = (
            f"<button type='button' class='{button_class}' "
            f"onclick=\"{html.escape(js, quote=True)}\">"
            "Kopiera Key</button>"
        )

    def _on_case_changed(self, change):
        if self._suspend_case_observer:
            return
        case_key = self._display_to_case_key(change.get("new"))
        state_key = self._state_key_for_case(case_key)
        values = self._load_values_for_key(state_key)
        self._set_active_state_key(state_key)
        if self._case_name_input is not None:
            self._case_name_input.value = ""
        self._refresh_case_controls()
        if values:
            self._apply_values(values)
            self._set_case_status("Laddat")

    def _on_case_name_changed(self, _change):
        self._refresh_case_controls()

    def _on_case_save_clicked(self, _button):
        case_key = ""
        if self._case_name_input is not None and str(self._case_name_input.value).strip():
            case_key = str(self._case_name_input.value).strip()
        elif self._case_combo is not None:
            case_key = self._display_to_case_key(self._case_combo.value)
        else:
            case_key = self._case_key
        self._save_case(case_key)

    def _on_case_rename_clicked(self, _button):
        new_case_key = "" if self._case_name_input is None else str(self._case_name_input.value).strip()
        self._rename_case(new_case_key)

    def _on_case_delete_clicked(self, _button):
        self._delete_active_case()

    def _on_case_reset_clicked(self, _button):
        self._reset_active_case()

    def _set_active_state_key(self, state_key):
        self._last_key = state_key
        self._case_key = self._case_key_from_state_key(state_key)
        self.key = self._case_key or None
        if self._case_combo is not None:
            self._suspend_case_observer = True
            try:
                display = self._case_display(self._case_key)
                if display not in list(self._case_combo.options):
                    self._case_combo.options = self._case_options()
                if display not in list(self._case_combo.options):
                    self._case_combo.options = list(self._case_combo.options) + [display]
                self._case_combo.value = display
            finally:
                self._suspend_case_observer = False
        self._refresh_case_controls()

    def _save_case(self, case_key):
        state_key = self._state_key_for_case(case_key)
        self._set_active_state_key(state_key)
        self._save_last_values()
        self._refresh_case_options()
        if self._case_name_input is not None:
            self._case_name_input.value = ""
        self._set_case_status("Sparat")

    def _rename_case(self, new_case_key):
        new_case_key = self._display_to_case_key(new_case_key)
        new_state_key = self._state_key_for_case(new_case_key)
        if new_state_key == self._last_key:
            self._set_case_status("Oförändrat namn")
            return
        values = self._collect_values()
        state = self._read_persisted_values()
        state.pop(self._last_key, None)
        state[new_state_key] = values
        meta = state.setdefault(self.STATE_META_KEY, {})
        meta.setdefault("last_by_function", {})[self._base_key] = new_state_key
        self._write_state(state)

        self._LAST_VALUES.pop(self._last_key, None)
        self._LAST_VALUES[new_state_key] = values
        self._LAST_BY_FUNCTION[self._base_key] = new_state_key
        self._set_active_state_key(new_state_key)
        self._refresh_case_options()
        if self._case_name_input is not None:
            self._case_name_input.value = ""
        self._set_case_status("Bytte namn")

    def _reset_active_case(self):
        values = self._load_values_for_key(self._last_key)
        if not values:
            return
        self._apply_values(values)
        if self._case_name_input is not None:
            self._case_name_input.value = ""
        self._set_case_status("Återställd")

    def _delete_active_case(self):
        state = self._read_persisted_values()
        state.pop(self._last_key, None)
        self._LAST_VALUES.pop(self._last_key, None)

        next_key = self._next_state_key_after_delete(state)
        meta = state.setdefault(self.STATE_META_KEY, {})
        last_by_function = meta.setdefault("last_by_function", {})
        if next_key:
            last_by_function[self._base_key] = next_key
        else:
            last_by_function.pop(self._base_key, None)
        self._write_state(state)

        if next_key:
            self._set_active_state_key(next_key)
            self._apply_values(self._load_values_for_key(next_key))
        else:
            self._set_active_state_key(self._base_key)
            self._apply_values({})
        self._LAST_BY_FUNCTION.pop(self._base_key, None)
        if next_key:
            self._LAST_BY_FUNCTION[self._base_key] = next_key
        self._refresh_case_options()
        if self._case_name_input is not None:
            self._case_name_input.value = ""
        self._refresh_case_controls()
        self._set_case_status("Tog bort")

    def _next_state_key_after_delete(self, state):
        keys = self._state_keys_for_function(state)
        if not keys:
            return None
        previous_latest = state.get(self.STATE_META_KEY, {}).get("last_by_function", {}).get(self._base_key)
        if previous_latest in keys:
            return previous_latest
        return keys[-1]

    def _state_keys_for_function(self, state):
        prefix = f"{self._base_key}:"
        keys = []
        if self._base_key in state:
            keys.append(self._base_key)
        keys.extend(key for key in state if key.startswith(prefix))
        return keys

    def _grid(self, children, columns=2):
        if columns not in (1, 2, 3):
            raise ValueError("En panelgrupp måste ha 1, 2 eller 3 kolumner.")
        return _styled(self._widgets.VBox(children), "anp-grid", f"anp-cols-{columns}")

    def _accordion(self, title, content, collapsed=True, summary=None):
        widgets = self._widgets
        accordion = widgets.Accordion(children=[content], selected_index=None if collapsed else 0)
        accordion.set_title(0, title)
        box = _styled(widgets.VBox([accordion]), "anp-section")
        self._sections[title] = accordion
        if summary is not None:
            text = _styled(widgets.HTML(""), "anp-section-summary")
            box.children = (accordion, text)
            box.add_class("anp-with-summary")
            self._summaries.append((text, summary))
        else:
            text = None

        def refresh_open(_change=None):
            expanded = accordion.selected_index is not None
            if expanded:
                box.add_class("anp-expanded")
            else:
                box.remove_class("anp-expanded")
            if text is not None:
                text.layout.display = "none" if expanded else None

        accordion.observe(refresh_open, names="selected_index")
        refresh_open()
        return box

    def _refresh_summaries(self):
        for widget, summary in self._summaries:
            widget.value = html.escape(str(summary() if callable(summary) else summary))

    def _fields_summary(self, names):
        parts = []
        fields = {field["name"]: field for field in self.schema.get("fields", [])}
        for name in names:
            field = fields[name]
            if not self._field_is_visible(field) or name not in self._field_widgets:
                continue
            value = self._field_widgets[name].value
            if field.get("type") == "choice":
                value = next((option["label"] for option in self._field_options(field) if option["value"] == value), value)
            elif isinstance(value, bool):
                if not value:
                    continue
                value = field.get("label", name)
            elif isinstance(value, (int, float)):
                value = f"{value:g}" + (" " + field["unit"] if field.get("unit") else "")
            parts.append(str(value))
        return " · ".join(parts)

    def _build_fields_box(self):
        fields = {field["name"]: field for field in self.schema.get("fields", [])}
        sections = self.schema.get("sections")
        if sections is None:
            grouped = {None: []}
            for field in fields.values():
                grouped.setdefault(field.get("group"), []).append(field["name"])
            sections = [{"fields": grouped.pop(None)}]
            for title, names in grouped.items():
                options = self.schema.get("groups", {}).get(title, {})
                sections.append({"title": title, "fields": names, "collapsible": True,
                                 "collapsed": options.get("collapsed", True)})
        used = set()

        def build(spec):
            first_figure = len(self._figure_records)
            names = spec.get("fields", [])
            for name in names:
                if name not in fields or name in used:
                    raise ValueError(f"Okänt eller upprepat fält i panelens sections: {name!r}.")
                used.add(name)
            content = self._widgets.VBox(self._build_field_section([fields[name] for name in names], spec.get("columns", 2)))
            descendants = list(names)
            if spec.get("sections"):
                children = []
                for subsection in spec["sections"]:
                    child, child_names = build(subsection)
                    children.append(child)
                    descendants.extend(child_names)
                nested = self._grid(children, min(len(children), spec.get("columns", 2)))
                nested.add_class("anp-subsections")
                content.children = (*content.children, nested)
            if spec.get("figure"):
                figure = self._build_figure(spec["figure"])
                max_width = spec["figure"].get("max_width")
                if max_width is not None:
                    if isinstance(max_width, bool) or not isinstance(max_width, int) or max_width <= 0:
                        raise ValueError("Figurens max_width måste vara ett positivt heltal i pixlar.")
                    figure.layout.max_width = f"{max_width}px"
                illustrated = _styled(self._widgets.VBox([figure, content]), "anp-illustrated-section")
                if spec["figure"].get("full_width") or not names and not spec.get("sections"):
                    illustrated.add_class("anp-figure-full")
                self._figure_records.append({"spec": spec["figure"], "widget": figure, "layout": illustrated})
                content = illustrated
            title = spec.get("title")
            if title and spec.get("collapsible", False):
                summary = spec.get("summary")
                if spec.get("summary_fields"):
                    summary = lambda spec=spec: self._fields_summary(spec["summary_fields"])
                wrapper = self._accordion(title, content, spec.get("collapsed", True), summary)
            elif title:
                heading = _styled(self._widgets.HTML(f"<h4>{html.escape(title)}</h4>"), "anp-section-heading")
                wrapper = _styled(self._widgets.VBox([heading, content]), "anp-section-static")
            else:
                wrapper = _styled(content, "anp-section-static", "anp-ungrouped")
            self._section_records.append({"widget": wrapper, "fields": [fields[name] for name in descendants],
                                          "figures": self._figure_records[first_figure:]})
            return wrapper, descendants

        rows = [build(spec)[0] for spec in sections]
        # Older schemas and newly added fields remain usable without layout metadata.
        remaining = [name for name in fields if name not in used]
        if remaining:
            rows.append(build({"fields": remaining})[0])
        self._setup_visibility_rules()
        self._setup_field_rules()
        self._restore_field_rules(self._initial_values)
        self._refresh_field_groups()
        self._setup_dynamic_figures()
        self._setup_help_checks()
        return self._widgets.VBox(rows)

    def _build_figure(self, spec):
        if spec.get("renderer"):
            # Loaded only by the presentation layer, never by the calculation.
            # The schema is trusted local Python metadata, not saved case data.
            return _styled(self._widgets.HTML(), "anp-figure-widget")
        # Package resources also work after installation, without the source PDF.
        resource = spec["resource"]
        mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml"}.get(Path(resource).suffix.lower())
        if mime is None:
            raise ValueError(f"Bildformatet stöds inte: {resource!r}.")
        data = files(spec["package"]).joinpath(resource).read_bytes()
        encoded = base64.b64encode(data).decode("ascii")
        caption = str(spec["caption_html"]) if spec.get("caption_html") else html.escape(spec.get("caption", ""))
        alt = html.escape(spec.get("alt", spec.get("caption", "")), quote=True)
        source = html.escape(spec.get("source", ""))
        credit = f'<span class="anp-figure-source">{source}</span>' if source else ""
        markup = (f'<figure class="anp-figure"><img src="data:{mime};base64,{encoded}" alt="{alt}">'
                  f'<figcaption>{caption}{credit}</figcaption></figure>')
        return _styled(self._widgets.HTML(markup), "anp-figure-widget")

    def _setup_dynamic_figures(self):
        for record in self._figure_records:
            spec = record["spec"]
            if not spec.get("renderer"):
                continue
            module, name = spec["renderer"].split(":", 1)
            record["render"] = getattr(import_module(module), name)
            for field in spec.get("fields", []):
                if field not in self._field_widgets:
                    raise ValueError(f"Okänt fält för dynamisk figur: {field!r}.")
                self._field_widgets[field].observe(
                    lambda _change, record=record: self._refresh_dynamic_figure(record), names="value")
            for name in spec.get("tables", []):
                if name not in self._table_widgets:
                    raise ValueError(f"Okänd tabell för dynamisk figur: {name!r}.")
            self._refresh_dynamic_figure(record)

    def _refresh_dynamic_figure(self, record):
        if self._suspend_case_observer or self._refreshing_field_rules:
            return
        spec = record["spec"]
        values = {name: self._field_widgets[name].value for name in spec.get("fields", [])}
        for name in spec.get("tables", []):
            values.update(self._table_widgets[name].values())
        try:
            drawing = record["render"](values)
        except (ValueError, TypeError, ArithmeticError) as exc:
            drawing = f'<p role="status">Skissen kan inte visas: {html.escape(str(exc))}</p>'
        caption = str(spec["caption_html"]) if spec.get("caption_html") else html.escape(spec.get("caption", ""))
        source = html.escape(spec.get("source", ""))
        credit = f'<span class="anp-figure-source">{source}</span>' if source else ""
        record["widget"].value = (f'<figure class="anp-figure anp-dynamic-figure">{drawing}'
                                  f'<figcaption>{caption}{credit}</figcaption></figure>')

    def _refresh_dynamic_figures(self):
        for record in self._figure_records:
            if "render" in record:
                self._refresh_dynamic_figure(record)

    def _build_field_section(self, fields, columns=2):
        rows, scalar_fields = [], []
        for field in fields:
            if field.get("type") == "table":
                if scalar_fields:
                    self._add_scalar_field_group(rows, scalar_fields, columns)
                    scalar_fields = []
                name = field["name"]
                table = _TableInput(self._widgets, field, self._initial_values.get(name),
                                    on_change=lambda name=name: self._table_changed(name))
                self._table_widgets[field["name"]] = table
                rows.append(table.widget)
            else:
                control = self._make_field_widget(field)
                self._field_widgets[field["name"]] = control
                self._field_rows[field["name"]] = self._field_row(field, control)
                scalar_fields.append(field)
        if scalar_fields:
            self._add_scalar_field_group(rows, scalar_fields, columns)
        return rows

    def _setup_field_rules(self):
        controllers = set()
        for field in self.schema.get("fields", []):
            if field.get("computed"):
                controllers.update(field["computed"]["fields"])
            for key in ("fixed_if", "presentation_if", "options_if"):
                if field.get(key):
                    controllers.update(self._visible_if_controller_names(field[key]))
        for name in controllers:
            controller = self._field_widgets.get(name)
            if controller is not None and hasattr(controller, "observe"):
                controller.observe(lambda _change: self._refresh_field_rules(), names="value")

    def _restore_field_rules(self, values):
        # Ett sparat låst fält innehåller sitt effektiva värde. Det tidigare
        # redigerbara värdet sparas separat och hör till respektive fall.
        self._fixed_values = {}
        remembered = values.get("__unfixed_values__", {})
        for field in self.schema.get("fields", []):
            rule = field.get("fixed_if")
            name = field["name"]
            if rule and name in self._field_widgets and self._field_is_visible({"visible_if": rule}):
                self._fixed_values[name] = remembered.get(name, self._field_widgets[name].value)
        self._refresh_field_rules()

    def _refresh_field_rules(self):
        if self._refreshing_field_rules or self._suspend_case_observer:
            return
        self._refreshing_field_rules = True
        try:
            for field in self.schema.get("fields", []):
                name = field["name"]
                widget = self._field_widgets.get(name)
                if widget is None:
                    continue
                if spec := field.get("computed"):
                    module, func = spec["calculator"].split(":", 1)
                    values = {k: self._field_widgets[k].value for k in spec["fields"]}
                    widget.value = getattr(import_module(module), func)(values)
                    widget.disabled = True
                elif field.get("readonly"):
                    widget.value = field["default"]
                    widget.disabled = True
                if field.get("options_if"):
                    self._set_choice_options(widget, field, widget.value)
                fixed = field.get("fixed_if")
                if fixed:
                    active = self._field_is_visible({"visible_if": fixed})
                    if active:
                        self._fixed_values.setdefault(name, widget.value)
                        widget.value = fixed["value"]
                    elif name in self._fixed_values:
                        widget.value = self._fixed_values.pop(name)
                    widget.disabled = active
                presentation = field.get("presentation_if")
                if presentation:
                    shown = dict(field)
                    if self._field_is_visible({"visible_if": presentation}):
                        shown.update({key: presentation[key] for key in ("label", "unit", "symbol") if key in presentation})
                    row = self._field_rows[name]
                    if field.get("type") != "bool":
                        row.children[0].value = self._field_label_html(shown)
                        row.children[1].value = self._field_symbol(shown)
                    widget.description = self._field_label(shown)
        finally:
            self._refreshing_field_rules = False
        self._refresh_dynamic_figures()

    def _add_scalar_field_group(self, rows, fields, columns=2):
        group_box = self._grid([], columns)
        self._scalar_field_groups.append({"box": group_box, "fields": list(fields)})
        rows.append(group_box)

    def _field_row(self, field, control):
        widgets = self._widgets
        if field.get("type") == "bool":
            row = widgets.VBox([control])
        else:
            label = widgets.HTML(self._field_label_html(field))
            symbol = widgets.HTML(self._field_symbol(field))
            row = widgets.VBox([label, symbol, control])
        if field.get("help_html") or field.get("help"):
            help_text = str(field["help_html"]) if field.get("help_html") else html.escape(str(field["help"]))
            help_widget = widgets.HTML(f'<div class="anp-field-help">{help_text}</div>')
            row.children = (*row.children, help_widget)
            if field.get("help_check"):
                self._help_checks.append({"spec": field["help_check"], "widget": help_widget})
        _styled(row, "anp-field")
        if field.get("span") in (2, 3):
            row.add_class(f"anp-span-{field['span']}")
        return row

    def _setup_help_checks(self):
        """Färga hjälptext via en ren kontroll i beräkningspaketet."""
        for record in self._help_checks:
            module, name = record["spec"]["validator"].split(":", 1)
            record["validate"] = getattr(import_module(module), name)
            for field in record["spec"]["fields"]:
                self._field_widgets[field].observe(
                    lambda _change, record=record: self._refresh_help_check(record), names="value")
            self._refresh_help_check(record)

    def _refresh_help_check(self, record):
        values = {name: self._field_widgets[name].value for name in record["spec"]["fields"]}
        valid = record["validate"](values)
        if isinstance(valid, tuple):
            valid, message = valid
            record["widget"].value = (
                f'<div class="anp-field-help" role="status">{html.escape(message)}</div>'
            )
        if valid:
            record["widget"].remove_class("anp-help-error")
        else:
            record["widget"].add_class("anp-help-error")

    def _setup_visibility_rules(self):
        rules = [*self.schema.get("fields", []), *(record["spec"] for record in self._figure_records)]
        for field in rules:
            visible_if = field.get("visible_if")
            if not visible_if:
                continue
            for controller_name in self._visible_if_controller_names(visible_if):
                controller = self._field_widgets.get(controller_name)
                if controller is None:
                    continue
                if hasattr(controller, "observe"):
                    controller.observe(lambda _change: self._refresh_field_groups(), names="value")

    def _refresh_field_groups(self):
        for record in self._figure_records:
            visible = self._field_is_visible(record["spec"])
            record["widget"].layout.display = None if visible else "none"
            if visible:
                record["layout"].add_class("anp-with-figure")
            else:
                record["layout"].remove_class("anp-with-figure")
        for group in self._scalar_field_groups:
            group["box"].children = [self._field_rows[field["name"]] for field in group["fields"] if self._field_is_visible(field)]
        for record in self._section_records:
            visible = (any(self._field_is_visible(field) for field in record["fields"])
                       or any(self._field_is_visible(figure["spec"]) for figure in record.get("figures", [])))
            record["widget"].layout.display = None if visible else "none"
        self._refresh_summaries()

    def _field_is_visible(self, field, values=None):
        visible_if = field.get("visible_if")
        if not visible_if:
            return True
        if "all" in visible_if:
            return all(self._field_is_visible({"visible_if": condition}, values) for condition in visible_if["all"])
        if values is not None:
            return self._visible_if_matches(values.get(visible_if.get("field")), visible_if)
        controller = self._field_widgets.get(visible_if.get("field"))
        if controller is None:
            return True
        return self._visible_if_matches(controller.value, visible_if)

    def _visible_if_controller_names(self, visible_if):
        if "all" in visible_if:
            names = []
            for condition in visible_if["all"]:
                names.extend(self._visible_if_controller_names(condition))
            return names
        field_name = visible_if.get("field")
        return [field_name] if field_name else []

    def _visible_if_matches(self, value, visible_if):
        if "equals" in visible_if:
            return value == visible_if["equals"]
        if "not_equals" in visible_if:
            return value != visible_if["not_equals"]
        if "in" in visible_if:
            return value in visible_if["in"]
        if "not_in" in visible_if:
            return value not in visible_if["not_in"]
        return True

    def _build_blocks_box(self):
        widgets = self._widgets
        rows = [_styled(widgets.HBox([widgets.Label(label) for label in ("Avsnitt", "Visa", "Etikett", "Rader")]), "anp-report-row", "anp-report-header")]
        block_defaults = self.schema.get("blocks", {})
        saved_blocks = self._initial_values.get("__blocks__", {})
        for name in ("MB", "ID", "DR", "EKV", "SR"):
            defaults = dict(self.DEFAULT_BLOCKS[name])
            defaults.update(block_defaults.get(name, {}))
            defaults.update(saved_blocks.get(name, {}))
            title = self.BLOCK_LABELS[name]
            visa = _styled(widgets.Checkbox(value=bool(defaults.get("visa", False)), description=f"Visa {title}", indent=False), "anp-check")
            block = {"visa": visa}
            controls = [widgets.Label(title), visa]
            if name != "MB":
                etikett = _styled(widgets.Checkbox(value=bool(defaults.get("etikett", True)), description=f"Etikett {title}", indent=False), "anp-check")
                rader = _styled(widgets.IntText(value=int(defaults.get("rader", 10)), description=f"Rader {title}", layout=self._input_layout), "anp-input")
                block.update({"etikett": etikett, "rader": rader})
                controls.extend([etikett, rader])
            else:
                controls.extend([widgets.Label(""), widgets.Label("")])
            self._block_widgets[name] = block
            rows.append(_styled(widgets.HBox(controls), "anp-report-row"))
        return self._accordion("Redovisning", widgets.VBox(rows), collapsed=True, summary=lambda: " · ".join(
            self.BLOCK_LABELS[name].split(" - ", 1)[-1] for name, block in self._block_widgets.items() if block["visa"].value
        ) or "Inga avsnitt valda")

    def _field_label(self, field):
        unit = field.get("unit", "")
        label = field.get("label", field["name"])
        return f"{label} [{unit}]" if unit else label

    def _field_label_html(self, field):
        label = html.escape(field.get("display_label", field.get("label", field["name"])))
        if field.get("tooltip"):
            tip = html.escape(field["tooltip"])
            # Like symbol and help_html, the optional graphic is trusted schema markup.
            graphic = field.get("tooltip_svg", "")
            label = (f'<span class="anp-hint" tabindex="0" aria-description="{tip}">{label}'
                     f'<span class="anp-tooltip" role="tooltip">{graphic}{tip}</span></span>')
        return f'<div class="anp-field-label">{label}</div>'

    def _field_symbol(self, field):
        symbol = field.get("symbol", field.get("latex", field.get("name", "")))
        unit = html.escape(field.get("unit", ""))
        text = " ".join(part for part in (symbol, f"[{unit}]" if unit else "") if part)
        return f'<div class="anp-field-meta">{text}</div>' if text else ""

    def _make_field_widget(self, field):
        control = self._create_field_widget(field)
        control.description = self._field_label(field)
        if field.get("type") == "bool" and field.get("widget") == "toggle":
            # ToggleButton renders plain text, even with description_allow_html.
            return _styled(control, "anp-toggle")
        if field.get("type") == "bool" and field.get("label_html"):
            control.description = field["label_html"]
            control.description_allow_html = True
        return _styled(control, "anp-check" if field.get("type") == "bool" else "anp-input")

    def _field_options(self, field, values=None):
        rule = field.get("options_if")
        if rule and self._field_is_visible({"visible_if": rule}, values):
            return rule["options"]
        return field.get("options", [])

    def _valid_choice(self, field, options, value):
        allowed = [item[1] for item in options]
        if value in allowed:
            return value
        default = field.get("default")
        return default if default in allowed else (allowed[0] if allowed else None)

    def _set_choice_options(self, widget, field, value, values=None):
        options = [(option["label"], option["value"]) for option in self._field_options(field, values)]
        if tuple(widget.options) != tuple(options):
            widget.options = options
        widget.value = self._valid_choice(field, options, value)

    def _preserved_state(self, values):
        # Retain explicitly named legacy fields without displaying or calculating them.
        return {name: values[name] for name in self.schema.get("preserve_state_fields", []) if name in values}

    def _create_field_widget(self, field):
        widgets = self._widgets
        field_type = field.get("type", "float")
        default = self._initial_values.get(field["name"], field.get("default"))
        description = ""
        if field_type == "float":
            return widgets.FloatText(
                value=float(default or 0.0),
                continuous_update=field.get("continuous_update", False),
                description=description,
                layout=self._input_layout,
                style=self._style,
            )
        if field_type == "int":
            return widgets.IntText(
                value=int(default or 0),
                continuous_update=field.get("continuous_update", False),
                description=description,
                layout=self._input_layout,
                style=self._style,
            )
        if field_type == "bool":
            if field.get("widget") == "toggle":
                return widgets.ToggleButton(
                    value=bool(default),
                    description="",
                    layout=widgets.Layout(width="auto", align_self="flex-start"),
                )
            return widgets.Checkbox(
                value=bool(default),
                description="",
                indent=False,
                layout=self._input_layout,
            )
        if field_type == "choice":
            initial = {f["name"]: f.get("default") for f in self.schema.get("fields", [])}
            initial.update(self._initial_values)
            options = [(option["label"], option["value"]) for option in self._field_options(field, initial)]
            if field.get("options_if"):
                default = self._valid_choice(field, options, default)
            return widgets.Dropdown(
                options=options,
                value=default,
                description=description,
                layout=self._input_layout,
                style=self._style,
            )
        if field_type == "text":
            return widgets.Text(
                value="" if default is None else str(default),
                description=description,
                layout=self._input_layout,
                style=self._style,
            )
        raise ValueError(f"Okänd fälttyp: {field_type!r}.")

    def _attach_autosave_observers(self):
        for widget in self._field_widgets.values():
            if hasattr(widget, "observe"):
                widget.observe(lambda _change: self._mark_dirty(), names="value")
        if self._case_name_input is not None and hasattr(self._case_name_input, "observe"):
            self._case_name_input.observe(lambda _change: self._refresh_case_controls(), names="value")
        for block in self._block_widgets.values():
            for widget in block.values():
                if hasattr(widget, "observe"):
                    widget.observe(lambda _change: self._mark_dirty(), names="value")

    def _mark_dirty(self):
        if not self._suspend_case_observer:
            self._set_case_status("Osparat")

    def _table_changed(self, name):
        self._mark_dirty()
        for record in self._figure_records:
            if "render" in record and name in record["spec"].get("tables", []):
                self._refresh_dynamic_figure(record)

    def _on_calculate_clicked(self, _button):
        self._output.clear_output()
        with self._output:
            try:
                self.calculate()
            except Exception as exc:
                try:
                    from IPython.display import display

                    display(exc)
                except ModuleNotFoundError:
                    print(exc)

    def to_px(self):
        self._refresh_field_rules()
        values = {}
        for name, widget in self._field_widgets.items():
            values[name] = widget.value
        for name, table in self._table_widgets.items():
            values.update(table.values())

        px = []
        for name in self.schema.get("px", []):
            if name not in values:
                raise ValueError(f"Saknar panelvärde för px-fältet {name!r}.")
            px.append(values[name])
        return px

    def calculate(self):
        from .calcblock import CalcBlock

        self.px = self.to_px()
        self.details = self.funktion(self.px)
        self.cb = CalcBlock(self.details)
        self._render_blocks()
        return self.details

    def _save_last_values(self):
        values = self._collect_values()
        self._LAST_VALUES[self._last_key] = values
        self._LAST_BY_FUNCTION[self._base_key] = self._last_key
        self._write_persisted_values()
        self._refresh_case_options()
        self._set_case_status("Sparat")

    def _collect_values(self):
        self._refresh_field_rules()
        values = dict(self._preserved_values)
        for name, widget in self._field_widgets.items():
            values[name] = widget.value
        for name, table in self._table_widgets.items():
            values[name] = table.rows_as_values()
        values["__blocks__"] = self._block_values()
        if self._fixed_values:
            values["__unfixed_values__"] = dict(self._fixed_values)
        return values

    def _apply_values(self, values):
        self._preserved_values = self._preserved_state(values)
        effective = {f["name"]: f.get("default") for f in self.schema.get("fields", [])}
        effective.update(values)
        self._suspend_case_observer = True
        try:
            for field in self.schema.get("fields", []):
                name = field["name"]
                if field.get("type") == "table":
                    table = self._table_widgets.get(name)
                    if table is not None:
                        table.set_rows(values.get(name, field.get("default_rows") or [{}]))
                    continue
                widget = self._field_widgets.get(name)
                if widget is not None:
                    if field.get("options_if"):
                        self._set_choice_options(widget, field, effective[name], effective)
                    else:
                        widget.value = effective[name]
            saved_blocks = values.get("__blocks__", {})
            for name, block in self._block_widgets.items():
                defaults = dict(self.DEFAULT_BLOCKS[name])
                defaults.update(self.schema.get("blocks", {}).get(name, {}))
                defaults.update(saved_blocks.get(name, {}))
                block["visa"].value = bool(defaults.get("visa", False))
                if name != "MB":
                    block["etikett"].value = bool(defaults.get("etikett", True))
                    block["rader"].value = int(defaults.get("rader", 10))
            self._refresh_field_groups()
        finally:
            self._suspend_case_observer = False
        self._restore_field_rules(values)
        self._refresh_case_controls()

    def _block_values(self):
        values = {}
        for name, block in self._block_widgets.items():
            block_values = {"visa": bool(block["visa"].value)}
            if name != "MB":
                block_values["etikett"] = bool(block["etikett"].value)
                block_values["rader"] = int(block["rader"].value)
            values[name] = block_values
        return values

    def _render_blocks(self):
        for name in ("MB", "ID", "DR", "EKV", "SR"):
            block = self._block_widgets[name]
            visa = bool(block["visa"].value)
            method = getattr(self.cb, name)
            if name == "MB":
                method(visa=visa)
            else:
                method(
                    visa=visa,
                    etikett=bool(block["etikett"].value),
                    rader=int(block["rader"].value),
                )


class _TableInput:
    def __init__(self, widgets, field, initial_rows=None, on_change=None):
        self.widgets = widgets
        self.field = field
        self.on_change = on_change
        self._input_layout = widgets.Layout(width="100%", min_width="0")
        self._style = {"description_width": "0px"}
        self.rows_box = widgets.VBox([])
        self.rows = []
        self.widget = self._build_widget()
        defaults = initial_rows or field.get("default_rows") or [{}]
        for row in defaults:
            self.add_row(row)

    def _row_layout(self):
        count = len(self.field.get("columns", []))
        return self.widgets.Layout(display="grid", grid_template_columns=f"28px repeat({count}, minmax(0, 1fr)) 70px")

    def _build_widget(self):
        widgets = self.widgets
        title = html.escape(self.field.get("label", self.field["name"]))
        add_button = _styled(widgets.Button(description=self.field.get("add_label", "+ Lägg till rad")), "anp-table-add")
        add_button.on_click(lambda _button: self.add_row({}))
        scroll = _styled(widgets.VBox([self._header_row(), self.rows_box]), "anp-table-scroll")
        heading = _styled(widgets.HTML(f"<h4>{title}</h4>"), "anp-section-heading")
        return _styled(widgets.VBox([heading, scroll, add_button]), "anp-table")

    def _header_row(self):
        widgets = self.widgets
        cells = [widgets.Label("Nr")]
        for column in self.field.get("columns", []):
            cells.append(widgets.HTML(self._column_header(column)))
        cells.append(widgets.Label(""))
        return _styled(widgets.HBox(cells, layout=self._row_layout()), "anp-table-row", "anp-table-header")

    def add_row(self, values):
        widgets = self.widgets
        controls = {}
        for column in self.field.get("columns", []):
            default = values.get(column["name"], column.get("default", 0.0))
            control = self._make_column_widget(column, default)
            if hasattr(control, "observe"):
                control.observe(lambda _change: self._notify_change(), names="value")
            controls[column["name"]] = control

        remove_button = widgets.Button(description="Ta bort")
        row = {"controls": controls, "widget": None}
        remove_button.on_click(lambda _button, row=row: self.remove_row(row))
        row["remove_button"] = remove_button
        row_widget = self._make_row_widget(row)
        row["widget"] = row_widget
        self.rows.append(row)
        self._refresh_rows()
        self._notify_change()

    def set_rows(self, rows):
        self.rows = []
        self.rows_box.children = []
        for row in rows or [{}]:
            self.add_row(row)

    def _make_row_widget(self, row):
        widgets = self.widgets
        cells = [widgets.Label("")]
        for column in self.field.get("columns", []):
            cells.append(row["controls"][column["name"]])
        cells.append(row["remove_button"])
        return _styled(widgets.HBox(cells, layout=self._row_layout()), "anp-table-row")

    def remove_row(self, row):
        if row in self.rows and len(self.rows) > 1:
            self.rows.remove(row)
            self._refresh_rows()
            self._notify_change()

    def _notify_change(self):
        if self.on_change is not None:
            self.on_change()

    def _refresh_rows(self):
        for index, row in enumerate(self.rows, 1):
            row["widget"].children[0].value = str(index)
            row["remove_button"].disabled = len(self.rows) == 1
            row["remove_button"].tooltip = f"Ta bort rad {index}"
            for column in self.field.get("columns", []):
                row["controls"][column["name"]].description = f"{self._column_label(column)}, rad {index}"
        self.rows_box.children = [row["widget"] for row in self.rows]

    def _column_label(self, column):
        unit = column.get("unit", "")
        label = column.get("label", column["name"])
        return f"{label} [{unit}]" if unit else label

    def _column_header(self, column):
        symbol = column.get("symbol", column.get("latex", column.get("name", "")))
        label = html.escape(column.get("label", column["name"]))
        unit = html.escape(column.get("unit", ""))
        meta = " ".join(part for part in (symbol, f"[{unit}]" if unit else "") if part)
        return f"<span>{label}</span>" + (f"<br><span>{meta}</span>" if meta else "")

    def _make_column_widget(self, column, default):
        control = self._create_column_widget(column, default)
        return _styled(control, "anp-check" if column.get("type") == "bool" else "anp-input")

    def _create_column_widget(self, column, default):
        widgets = self.widgets
        column_type = column.get("type", "float")
        if column_type == "float":
            return widgets.FloatText(
                value=float(default or 0.0),
                description="",
                layout=self._input_layout,
                style=self._style,
            )
        if column_type == "int":
            return widgets.IntText(
                value=int(default or 0),
                description="",
                layout=self._input_layout,
                style=self._style,
            )
        if column_type == "text":
            return widgets.Text(
                value="" if default is None else str(default),
                description="",
                layout=self._input_layout,
                style=self._style,
            )
        if column_type == "choice":
            options = [(option["label"], option["value"]) for option in column.get("options", [])]
            return widgets.Dropdown(
                options=options,
                value=default,
                description="",
                layout=self._input_layout,
                style=self._style,
            )
        if column_type == "bool":
            return widgets.Checkbox(value=bool(default), description="")
        raise ValueError(f"Okänd tabellkolumntyp: {column_type!r}.")

    def values(self):
        result = {}
        for output_name in self.field.get("outputs", []):
            result[output_name] = []

        for row in self.rows:
            for column in self.field.get("columns", []):
                output = column.get("output", column["name"])
                if output in result:
                    result[output].append(row["controls"][column["name"]].value)
        return result

    def rows_as_values(self):
        values = []
        for row in self.rows:
            row_values = {}
            for column in self.field.get("columns", []):
                row_values[column["name"]] = row["controls"][column["name"]].value
            values.append(row_values)
        return values
