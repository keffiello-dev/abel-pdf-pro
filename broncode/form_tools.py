"""Typed AcroForm editing on an isolated PDF candidate."""
import fitz

SUPPORTED = {fitz.PDF_WIDGET_TYPE_TEXT, fitz.PDF_WIDGET_TYPE_CHECKBOX,
             fitz.PDF_WIDGET_TYPE_RADIOBUTTON, fitz.PDF_WIDGET_TYPE_COMBOBOX,
             fitz.PDF_WIDGET_TYPE_LISTBOX}


def list_fields(doc):
    groups = {}
    for pno in range(len(doc)):
        page = doc[pno]
        for w in page.widgets() or []:
            name = w.field_name or f'#{w.xref}'
            group = groups.setdefault(name, dict(name=name, type=w.field_type,
                type_name=w.field_type_string, value=w.field_value,
                protected=False, options=[], widgets=[], maxlen=0, flags=w.field_flags))
            group['protected'] |= bool(w.field_flags & 1) or w.field_type not in SUPPORTED
            group['protected'] |= w.field_type == fitz.PDF_WIDGET_TYPE_LISTBOX and bool(w.field_flags & (1 << 21))
            if group['type'] != w.field_type: group['protected'] = True
            group['widgets'].append((pno, w.xref))
            if w.text_maxlen:
                group['maxlen'] = min(group['maxlen'] or w.text_maxlen, w.text_maxlen)
            options = w.choice_values or []
            if w.field_type in (fitz.PDF_WIDGET_TYPE_CHECKBOX, fitz.PDF_WIDGET_TYPE_RADIOBUTTON):
                options = (w.button_states() or {}).get('normal', [])
                options = [v for v in options if v != 'Off']
                if w.field_value and w.field_value != 'Off': group['value'] = w.field_value
            for option in options:
                # Choice export/display pairs are exposed as export values.
                option = option[0] if isinstance(option, (list, tuple)) else option
                if option not in group['options']: group['options'].append(option)
    return list(groups.values())


def filled_candidate(doc, changes):
    fields = {f['name']: f for f in list_fields(doc)}
    for name, value in changes.items():
        if name not in fields: raise ValueError(f'Onbekend veld: {name}')
        f = fields[name]
        if f['protected']: raise ValueError(f'Beschermd of niet ondersteund veld: {name}')
        if f['type'] == fitz.PDF_WIDGET_TYPE_CHECKBOX:
            if type(value) is not bool: raise ValueError(f'{name}: kies aangevinkt of uit')
        elif not isinstance(value, str): raise ValueError(f'{name}: tekstwaarde vereist')
        elif f['type'] == fitz.PDF_WIDGET_TYPE_TEXT:
            if f['maxlen'] and len(value) > f['maxlen']: raise ValueError(f'{name}: maximaal {f["maxlen"]} tekens')
        elif value not in f['options']:
            raise ValueError(f'{name}: kies een geldige optie')
    candidate = fitz.open(stream=doc.tobytes(garbage=0, deflate=False, no_new_id=True), filetype='pdf')
    try:
        for name, value in changes.items():
            f = fields[name]
            for pno, xref in f['widgets']:
                page = candidate[pno]; w = page.load_widget(xref)
                if f['type'] in (fitz.PDF_WIDGET_TYPE_CHECKBOX, fitz.PDF_WIDGET_TYPE_RADIOBUTTON):
                    states = (w.button_states() or {}).get('normal', [])
                    on = next((s for s in states if s != 'Off'), None)
                    w.field_value = (on if value else 'Off') if f['type'] == fitz.PDF_WIDGET_TYPE_CHECKBOX else (value if value in states else 'Off')
                else: w.field_value = value
                w.update()
            if f['type'] in (fitz.PDF_WIDGET_TYPE_CHECKBOX, fitz.PDF_WIDGET_TYPE_RADIOBUTTON):
                for pno, xref in f['widgets']:
                    page = candidate[pno]; w = page.load_widget(xref)
                    states = (w.button_states() or {}).get('normal', [])
                    on = next((s for s in states if s != 'Off'), 'Off')
                    state = (on if value else 'Off') if f['type'] == fitz.PDF_WIDGET_TYPE_CHECKBOX else (value if value in states else 'Off')
                    pdfname = '/' + ''.join(chr(b) if 33 <= b <= 126 and chr(b) not in '#%()/<>[]{}' else f'#{b:02X}' for b in state.encode('utf-8'))
                    candidate.xref_set_key(xref, 'AS', pdfname)
                    parent_type, parent_ref = candidate.xref_get_key(xref, 'Parent')
                    if parent_type == 'xref':
                        parent_xref = int(parent_ref.split()[0])
                        group_state = value if f['type'] == fitz.PDF_WIDGET_TYPE_RADIOBUTTON else state
                        group_name = '/' + ''.join(chr(b) if 33 <= b <= 126 and chr(b) not in '#%()/<>[]{}' else f'#{b:02X}' for b in group_state.encode('utf-8'))
                        candidate.xref_set_key(parent_xref, 'V', group_name)
                        candidate.xref_set_key(xref, 'V', 'null')
                    else: candidate.xref_set_key(xref, 'V', pdfname)
        return candidate
    except Exception:
        candidate.close()
        raise
