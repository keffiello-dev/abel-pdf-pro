import os, sys, json, shutil, subprocess, time, re, threading, queue, traceback, platform
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
import fitz
import edition
import full_save
import hashlib
import base64
from datetime import datetime, timezone
from pathlib import Path
from PIL import Image, ImageTk, ImageOps, ImageFilter
from print_options import parse_page_range, print_dpi, fit_to_page
from selected_edit import replace_selected_text
from heading_ui import open_heading_numbers
from page_text import page_text, search_page
from form_ui import open_forms
from signature_ui import digital_sign_pdf as certificate_sign_pdf, verify_signed_pdf as certificate_verify_pdf
from office_tools import save_verified_version, redact_area, verify_redaction_file, ocr_page_quality, discover_pdfa_tools, create_validated_pdfa, count_text_matches, create_private_copy

APP_NAME = "ABEL PDF Pro"
VERSION = "5.6.1"
CONFIG_DIR = edition.config_dir()
CONFIG_FILE = os.path.join(CONFIG_DIR, "settings.json")
RECOVERY_DIR = os.path.join(CONFIG_DIR, "recovery")
LOG_FILE = os.path.join(CONFIG_DIR, "abel_pdf_pro.log")


def resource_path(name):
    """Vind meegebundelde bestanden zowel vanuit broncode als PyInstaller EXE."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def load_settings():
    os.makedirs(CONFIG_DIR, exist_ok=True)
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"recent": [], "theme": "light", "ocr_dpi": 300, "ocr_language": "auto", "ocr_preprocess": True}


def save_settings(data):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = CONFIG_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, CONFIG_FILE)
    except Exception:
        pass


class PdfTab:
    def __init__(self, notebook, path, app):
        self.app = app
        self.path = path
        self.doc = fitz.open(path)
        self.password = None
        if self.doc.needs_pass:
            pw = simpledialog.askstring("Beveiligde PDF", "Voer het wachtwoord van deze PDF in:", show="*", parent=app)
            if not pw or not self.doc.authenticate(pw):
                try:
                    self.doc.close()
                except Exception:
                    pass
                raise RuntimeError("Het wachtwoord is onjuist of de PDF is niet ontgrendeld.")
            self.password = pw
        if not self.doc.is_pdf or len(self.doc) == 0:
            self.doc.close()
            raise RuntimeError("Dit bestand bevat geen leesbare PDF-pagina’s.")
        self.page_index = 0
        self.zoom = 1.0
        self.fit_mode = "width"
        self.modified = False
        self.revision = 0
        self.search_term = ""
        self.search_hits = []
        self.search_pos = -1
        self.thumb_photos = {}
        self.photo = None
        self.render_x = 0
        self.render_y = 20
        self.render_zoom = 1.0
        self.pending_click_action = None
        self.undo_stack = []
        self.history_undo = []
        self.history_redo = []
        self.history_limit = 20
        from pdf_history import DiskHistory
        self._history_store = DiskHistory(max_entries=self.history_limit)
        self.drag_page_index = None
        self.ink_mode = False
        self.ink_points = []
        # v4.4: muisselectie van PDF-tekst
        self.selection_start = None
        self.selection_rect = None
        self.selected_text = ""
        self.selection_canvas_id = None
        self._render_after_id = None
        self._last_render_key = None
        self.thumb_limit = 36
        self._autosave_after_id = None

        self.frame = ttk.Frame(notebook)
        self.pane = ttk.Panedwindow(self.frame, orient="horizontal")
        self.pane.pack(fill="both", expand=True)

        self.side = ttk.Frame(self.pane, width=220)
        self.viewer = ttk.Frame(self.pane)
        self.pane.add(self.side, weight=0)
        self.pane.add(self.viewer, weight=1)

        side_top = ttk.Frame(self.side, padding=6)
        side_top.pack(fill="x")
        ttk.Label(side_top, text="Pagina's", font=("Segoe UI", 10, "bold")).pack(side="left")
        ttk.Button(side_top, text="Vernieuwen", command=self.refresh_thumbnails).pack(side="right")

        self.thumb_canvas = tk.Canvas(self.side, width=210, highlightthickness=0)
        self.thumb_scroll = ttk.Scrollbar(self.side, orient="vertical", command=self.thumb_canvas.yview)
        self.thumb_inner = ttk.Frame(self.thumb_canvas)
        self.thumb_inner.bind("<Configure>", lambda e: self.thumb_canvas.configure(scrollregion=self.thumb_canvas.bbox("all")))
        self.thumb_canvas.create_window((0, 0), window=self.thumb_inner, anchor="nw")
        self.thumb_canvas.configure(yscrollcommand=self.thumb_scroll.set)
        self.thumb_canvas.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=(0, 6))
        self.thumb_scroll.pack(side="right", fill="y", pady=(0, 6))

        self.canvas = tk.Canvas(self.viewer, bg=getattr(app, "palette", {}).get("viewer", "#3d4652"), highlightthickness=0)
        self.vbar = ttk.Scrollbar(self.viewer, orient="vertical", command=self.canvas.yview)
        self.hbar = ttk.Scrollbar(self.viewer, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=self.vbar.set, xscrollcommand=self.hbar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vbar.grid(row=0, column=1, sticky="ns")
        self.hbar.grid(row=1, column=0, sticky="ew")
        self.viewer.rowconfigure(0, weight=1)
        self.viewer.columnconfigure(0, weight=1)

        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Button-1>", self._canvas_click)
        self.canvas.bind("<B1-Motion>", self._canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self._canvas_release)
        self.canvas.bind("<Button-3>", self._selection_context_menu)
        self.viewer.bind("<Configure>", lambda e: self.schedule_render(150))
        self._thumb_after_id = self.app.after(80, self.refresh_thumbnails)
        self._autosave_after_id = self.app.after(60000, self.autosave_recovery)

    def schedule_render(self, delay=80, highlights=None):
        try:
            if self._render_after_id is not None:
                self.app.after_cancel(self._render_after_id)
        except Exception:
            pass
        self._render_after_id = self.app.after(delay, lambda: self.render(highlights))

    def mark_modified(self):
        self._ocr_review = {}
        self.modified = True
        self.revision += 1
        self._last_render_key = None
        try:
            self.app.update_tab_title(self)
        except Exception:
            pass

    def mark_saved(self):
        self.modified = False
        self._last_render_key = None
        try:
            self.app.update_tab_title(self)
        except Exception:
            pass

    def recovery_path(self):
        try:
            os.makedirs(RECOVERY_DIR, exist_ok=True)
            stem = hashlib.sha1(os.path.abspath(self.path).encode("utf-8", "ignore")).hexdigest()
            return os.path.join(RECOVERY_DIR, stem + ".pdf")
        except Exception:
            return None

    def autosave_recovery(self):
        try:
            if getattr(self.app, "_background_jobs", 0) > 0:
                return
            if self.modified and self.doc and self.page_count:
                rp = self.recovery_path()
                if rp:
                    tmp = rp + ".tmp"
                    if os.path.exists(tmp):
                        os.remove(tmp)
                    full_save.write(self.doc, tmp, getattr(self, "password", None))
                    os.replace(tmp, rp)
                    meta = rp + ".json"
                    with open(meta + ".tmp", "w", encoding="utf-8") as f:
                        json.dump({"source": self.path, "saved": time.time()}, f)
                    os.replace(meta + ".tmp", meta)
        except Exception:
            pass
        finally:
            try:
                self._autosave_after_id = self.app.after(60000, self.autosave_recovery)
            except Exception:
                pass

    def clear_recovery(self):
        rp = self.recovery_path()
        if not rp:
            return
        for p in (rp, rp + ".json", rp + ".tmp", rp + ".json.tmp"):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass

    def cleanup(self):
        try:
            if self._render_after_id is not None:
                self.app.after_cancel(self._render_after_id)
        except Exception:
            pass
        try:
            if self._autosave_after_id is not None:
                self.app.after_cancel(self._autosave_after_id)
        except Exception:
            pass
        try:
            self.doc.close()
        except Exception:
            pass
        self._history_store.close()

    @property
    def page_count(self):
        return len(self.doc)

    def refresh_thumbnails(self):
        for w in self.thumb_inner.winfo_children():
            w.destroy()
        self.thumb_photos = {}
        limit = min(self.page_count, self.thumb_limit)
        for i in range(limit):
            try:
                page = self.doc[i]
                pix = page.get_pixmap(matrix=fitz.Matrix(.13, .13), alpha=False, annots=False)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                ph = ImageTk.PhotoImage(img)
                self.thumb_photos[i] = ph
                relief = "sunken" if i == self.page_index else "groove"
                b = tk.Button(self.thumb_inner, image=ph, text=f"Pagina {i+1}", compound="top",
                              command=lambda n=i: self.goto(n), relief=relief, bd=1, bg="#f7f7f7")
                b.page_index = i
                b.bind("<ButtonPress-1>", lambda e, n=i: self._thumb_drag_start(n))
                b.bind("<ButtonRelease-1>", self._thumb_drag_end)
                b.pack(fill="x", padx=5, pady=4)
            except Exception:
                ttk.Button(self.thumb_inner, text=f"Pagina {i+1}",
                           command=lambda n=i: self.goto(n)).pack(fill="x", padx=5, pady=3)
        if self.page_count > limit:
            ttk.Label(self.thumb_inner, text=f"{limit} van {self.page_count} miniaturen geladen.",
                      wraplength=180).pack(padx=8, pady=(8, 4))
            ttk.Button(self.thumb_inner, text="Meer miniaturen laden",
                       command=self.load_more_thumbnails).pack(fill="x", padx=8, pady=(0, 8))

    def load_more_thumbnails(self):
        self.thumb_limit = min(self.page_count, self.thumb_limit + 36)
        self.refresh_thumbnails()

    def _thumb_drag_start(self, n):
        self.drag_page_index = n

    def _thumb_drag_end(self, event):
        if self.drag_page_index is None:
            return
        try:
            target = event.widget.winfo_containing(event.x_root, event.y_root)
            while target is not None and not hasattr(target, "page_index"):
                target = getattr(target, "master", None)
            if target is None:
                self.drag_page_index = None
                return
            src = self.drag_page_index
            dst = int(target.page_index)
            self.drag_page_index = None
            if src == dst:
                return
            order = list(range(self.page_count))
            item = order.pop(src)
            order.insert(dst, item)
            self.doc.select(order)
            self.page_index = dst
            self.mark_modified()
            self.refresh_thumbnails()
            self.render()
            self.app.refresh_status()
            self.app.status.set("Pagina verplaatst door slepen. Gebruik Opslaan als om te bewaren.")
        except Exception as e:
            self.drag_page_index = None
            messagebox.showerror("Pagina verplaatsen", str(e))

    def goto(self, n):
        if 0 <= n < self.page_count:
            self.page_index = n
            self.render()
            self.app.refresh_status()

    def _wheel(self, e):
        if e.state & 0x0004:
            self.zoom = max(.25, min(5.0, self.effective_zoom() + (.1 if e.delta > 0 else -.1)))
            self.fit_mode = "custom"
            self.render()
            self.app.refresh_status()
        else:
            self.canvas.yview_scroll(int(-e.delta / 120) * 3, "units")

    def effective_zoom(self):
        if self.fit_mode == "custom":
            return self.zoom
        rect = self.doc[self.page_index].rect
        w = max(250, self.canvas.winfo_width() - 60)
        h = max(250, self.canvas.winfo_height() - 60)
        if self.fit_mode == "width":
            return max(.15, w / rect.width)
        return max(.15, min(w / rect.width, h / rect.height))

    def render(self, highlights=None):
        self._render_after_id = None
        if not self.doc or self.page_count == 0:
            return
        try:
            page = self.doc[self.page_index]
            z = self.effective_zoom()
            highlight_key = tuple(tuple(round(float(v), 2) for v in fitz.Rect(r)) for r in (highlights or []))
            key = (self.page_index, round(z, 3), page.rotation, self.revision, highlight_key)
            if key == self._last_render_key and self.photo is not None:
                return
            matrix = fitz.Matrix(z, z)
            pix = page.get_pixmap(matrix=matrix, alpha=False, annots=True)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            self.photo = ImageTk.PhotoImage(img)
            self.canvas.delete("all")
            cw = max(self.canvas.winfo_width(), pix.width + 60)
            x = max(30, (cw - pix.width) // 2)
            y = 20
            self.render_x, self.render_y, self.render_zoom = x, y, z
            self.canvas.create_rectangle(x + 6, y + 7, x + pix.width + 8, y + pix.height + 9,
                                         fill="#2c2f33", outline="")
            self.canvas.create_image(x, y, anchor="nw", image=self.photo)
            if highlights:
                for rect in highlights:
                    r = fitz.Rect(rect) * matrix
                    self.canvas.create_rectangle(x+r.x0, y+r.y0, x+r.x1, y+r.y1,
                                                 outline="#ff9900", width=3)
            self.canvas.configure(scrollregion=(0, 0, cw, pix.height + 55))
            self._last_render_key = key
        except Exception as e:
            self.app.status.set(f"Renderfout: {e}")

    def begin_click_action(self, kind, payload):
        self.pending_click_action = (kind, payload)
        self.app.status.set("Klik op de gewenste plek in de PDF.")
        self.canvas.configure(cursor="crosshair")

    def begin_ink(self):
        self.pending_click_action = None
        self.ink_mode = True
        self.ink_points = []
        self.canvas.configure(cursor="pencil")
        self.app.status.set("Vrij tekenen actief: houd de linkermuisknop ingedrukt en teken op de pagina.")

    def _event_to_page(self, event):
        cx = self.canvas.canvasx(event.x); cy = self.canvas.canvasy(event.y)
        point = fitz.Point((cx-self.render_x)/self.render_zoom,(cy-self.render_y)/self.render_zoom)*self.doc[self.page_index].derotation_matrix
        return cx, cy, point.x, point.y

    def _canvas_drag(self, event):
        if not self.ink_mode:
            if self.selection_start is not None and not self.pending_click_action:
                cx, cy, px, py = self._event_to_page(event)
                page = self.doc[self.page_index]
                bounds = page.rect * page.derotation_matrix
                px = min(max(px, bounds.x0), bounds.x1)
                py = min(max(py, bounds.y0), bounds.y1)
                x0, y0 = self.selection_start
                self.selection_rect = fitz.Rect(min(x0, px), min(y0, py), max(x0, px), max(y0, py))
                if self.selection_canvas_id:
                    self.canvas.delete(self.selection_canvas_id)
                r = self.selection_rect
                self.selection_canvas_id = self.canvas.create_rectangle(
                    self.render_x + r.x0*self.render_zoom, self.render_y + r.y0*self.render_zoom,
                    self.render_x + r.x1*self.render_zoom, self.render_y + r.y1*self.render_zoom,
                    outline="#1473e6", width=2, dash=(4,2))
            return
        cx, cy, px, py = self._event_to_page(event)
        page = self.doc[self.page_index]
        if not (page.rect * page.derotation_matrix).contains(fitz.Point(px, py)):
            return
        self.ink_points.append((px, py))
        if len(self.ink_points) >= 2:
            a = fitz.Point(self.ink_points[-2]) * page.rotation_matrix
            b = fitz.Point(self.ink_points[-1]) * page.rotation_matrix
            self.canvas.create_line(
                self.render_x + a[0]*self.render_zoom,
                self.render_y + a[1]*self.render_zoom,
                self.render_x + b[0]*self.render_zoom,
                self.render_y + b[1]*self.render_zoom,
                width=2, fill="#d93025"
            )

    def _canvas_release(self, event):
        if not self.ink_mode:
            if self.selection_start is not None and not self.pending_click_action:
                try:
                    if self.selection_rect and self.selection_rect.width > 2 and self.selection_rect.height > 2:
                        page = self.doc[self.page_index]
                        self.selected_text = page_text(page, self.selection_rect).strip()
                        if self.selected_text:
                            self.app.status.set(f"Tekst geselecteerd ({len(self.selected_text)} tekens). Druk Ctrl+C of rechtsklik > Kopiëren.")
                        else:
                            self.app.status.set("Geen selecteerbare tekst in dit gebied. Gebruik OCR als dit een scan is.")
                    else:
                        self.selected_text = ""
                finally:
                    self.selection_start = None
            return
        if len(self.ink_points) < 2:
            return
        try:
            if not self.remember_before_edit():return
            page = self.doc[self.page_index]
            stroke = [fitz.Point(x, y) for x, y in self.ink_points]
            annot = page.add_ink_annot([stroke])
            annot.set_colors(stroke=(0.85, 0.1, 0.1))
            annot.set_border(width=1.5)
            annot.update()
            self.undo_stack.append((self.page_index, annot.xref))
            self.mark_modified()
            self.ink_points = []
            self.render()
            self.refresh_thumbnails()
            self.app.status.set("Tekening toegevoegd. Klik opnieuw en teken verder, of druk Esc om te stoppen.")
        except Exception as e:
            self.ink_mode = False
            self.canvas.configure(cursor="")
            messagebox.showerror("Vrij tekenen", str(e))

    def stop_tools(self):
        self.pending_click_action = None
        self.ink_mode = False
        self.ink_points = []
        self.canvas.configure(cursor="")

    def _canvas_click(self, event):
        if not self.pending_click_action:
            if not self.ink_mode:
                cx, cy, px, py = self._event_to_page(event)
                page = self.doc[self.page_index]
                if (page.rect * page.derotation_matrix).contains(fitz.Point(px, py)):
                    self.selection_start = (px, py)
                    self.selection_rect = None
                    self.selected_text = ""
                    if self.selection_canvas_id:
                        self.canvas.delete(self.selection_canvas_id)
                        self.selection_canvas_id = None
                    self.canvas.configure(cursor="xterm")
                    self.app.status.set("Sleep over de tekst die je wilt selecteren.")
            return
        kind, payload = self.pending_click_action
        cx, cy, px, py = self._event_to_page(event)
        page = self.doc[self.page_index]
        bounds = page.rect * page.derotation_matrix
        if not (page.rect * page.derotation_matrix).contains(fitz.Point(px, py)):
            self.app.status.set("Klik binnen de witte PDF-pagina.")
            return
        try:
            if not self.remember_before_edit():return
            if kind == "note":
                annot = page.add_text_annot(fitz.Point(px, py), payload)
                annot.set_info(title="ABEL PDF Pro", content=payload)
                annot.update()
            elif kind == "text":
                rect = fitz.Rect(px, py, min(px + 220, bounds.x1 - 5), min(py + 80, bounds.y1 - 5))
                annot = page.add_freetext_annot(rect, payload, fontsize=11)
                annot.update()
            elif kind in ("image", "signature"):
                image_path, width, height = payload
                rect = fitz.Rect(px, py,
                                 min(px + width, bounds.x1 - 5),
                                 min(py + height, bounds.y1 - 5))
                page.insert_image(rect, filename=image_path, keep_proportion=True)
                self.mark_modified()
                self.pending_click_action = None
                self.canvas.configure(cursor="")
                self.render()
                self.refresh_thumbnails()
                self.app.status.set("Afbeelding geplaatst. Gebruik Opslaan als om te bewaren.")
                return
            else:
                return
            self.undo_stack.append((self.page_index, annot.xref))
            self.mark_modified()
            self.pending_click_action = None
            self.canvas.configure(cursor="")
            self.render()
            self.refresh_thumbnails()
            self.app.status.set("Annotatie toegevoegd. Gebruik Opslaan als om te bewaren.")
        except Exception as e:
            self.pending_click_action = None
            self.canvas.configure(cursor="")
            messagebox.showerror("Annotatie", str(e))

    def copy_selected_text(self):
        if not self.selected_text:
            return False
        self.app.clipboard_clear()
        self.app.clipboard_append(self.selected_text)
        self.app.update_idletasks()
        self.app.status.set(f"Geselecteerde tekst gekopieerd ({len(self.selected_text)} tekens).")
        return True

    def _selection_context_menu(self, event):
        menu = tk.Menu(self.canvas, tearoff=0)
        has_selection = bool(self.selected_text)
        menu.add_command(label="Geselecteerde tekst kopiëren", command=self.copy_selected_text, state=("normal" if has_selection else "disabled"))
        menu.add_command(label="Geselecteerde tekst vervangen...", command=self.app.replace_mouse_selection, state=("normal" if has_selection else "disabled"))
        menu.add_command(label="Geselecteerde tekst verwijderen...", command=self.app.delete_mouse_selection, state=("normal" if has_selection else "disabled"))
        menu.add_command(label="Gebied definitief zwart maken...", command=self.app.redact_mouse_selection, state=("normal" if self.selection_rect else "disabled"))
        menu.add_command(label="Hele paginatekst kopiëren", command=self.app.copy_current_page_text)
        menu.add_separator()
        menu.add_command(label="Selectie wissen", command=self.clear_text_selection, state=("normal" if self.selection_rect else "disabled"))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def clear_text_selection(self):
        self.selection_start = None
        self.selection_rect = None
        self.selected_text = ""
        if self.selection_canvas_id:
            try: self.canvas.delete(self.selection_canvas_id)
            except Exception: pass
        self.selection_canvas_id = None
        self.canvas.configure(cursor="")
        self.app.status.set("Tekstselectie gewist.")

    def _history_snapshot(self):
        return self._history_store.snapshot(self.doc)

    def remember_before_edit(self):
        try:
            saved = (self._history_snapshot(), self.page_index)
            self._history_store.discard(self.history_redo)
            self.history_undo.append(saved)
            self._history_store.trim(self.history_undo, self.history_redo)
            return True
        except Exception as e:
            self.app.status.set(f"Herstelpunt kon niet worden opgeslagen: {e}")
            return False

    def _restore_history(self, stack_from, stack_to):
        if not stack_from:return False
        current = None; restored = None
        try:
            current = (self._history_snapshot(), self.page_index)
            path, page_no = stack_from[-1]
            restored = fitz.open(path)
            if not len(restored):raise RuntimeError("Herstelpunt bevat geen pagina’s.")
            old = self.doc; old_active = self._history_store.active
            self.doc = restored; restored = None
            old.close()
            self._history_store.active = path
            if old_active and old_active != path:old_active.unlink(missing_ok=True)
            stack_from.pop(); stack_to.append(current)
            self._history_store.trim(self.history_undo, self.history_redo)
            self.page_index = min(max(0, page_no), max(0, len(self.doc)-1))
            self.undo_stack.clear(); self._ocr_review = {}
            self.mark_modified(); self.refresh_thumbnails(); self.render()
            return True
        except Exception as e:
            if restored:restored.close()
            if current and current not in stack_to:current[0].unlink(missing_ok=True)
            self.app.status.set(f"Ongedaan maken/opnieuw uitvoeren mislukt: {e}")
            return False

    def undo_edit(self):
        return self._restore_history(self.history_undo, self.history_redo)

    def redo_edit(self):
        return self._restore_history(self.history_redo, self.history_undo)

    def undo_last_annotation(self):
        if not self.undo_stack:
            return False
        pno, xref = self.undo_stack.pop()
        try:
            page = self.doc[pno]
            annot = page.load_annot(xref)
            if annot:
                page.delete_annot(annot)
                self.mark_modified()
                self.page_index = pno
                self.render()
                self.refresh_thumbnails()
                return True
        except Exception:
            pass
        return False


from pdf_v5 import install_viewer, make_searchable
install_viewer(PdfTab)

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.settings = load_settings()
        self._background_jobs = 0
        self._speech_process = None
        self._fullscreen = False
        self._closed_documents = []
        self.settings.setdefault("ocr_dpi", 300)
        self.settings.setdefault("ocr_language", "auto")
        self.settings.setdefault("ocr_preprocess", True)
        self.title(f"{APP_NAME} {VERSION}")
        try:
            icon_file = resource_path("abel_pdf_pro.ico")
            if os.path.exists(icon_file):
                self.iconbitmap(default=icon_file)
        except Exception:
            pass
        self.geometry("1480x920")
        self.minsize(1020, 680)
        self.tabs = {}
        self._style()
        self._menu()
        self._ui()
        self._keys()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(350, self.check_recovery_files)
        self.after(900, self.first_run_pdf_association)
        if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
            self.after(150, lambda: self.load_pdf(sys.argv[1]))
        else:
            self.after(100, self.show_welcome)
            self.after(700, self.restore_last_session)

    def report_callback_exception(self, exc, val, tb):
        """Log onverwachte GUI-fouten en toon een bruikbare melding zonder de app stil te laten crashen."""
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write("\n" + "="*72 + "\n")
                f.write(datetime.now().isoformat(timespec="seconds") + "\n")
                traceback.print_exception(exc, val, tb, file=f)
        except Exception:
            pass
        try:
            self.status.set("Er is een onverwachte fout opgetreden; details zijn gelogd.")
        except Exception:
            pass
        try:
            messagebox.showerror("ABEL PDF Pro", f"Er is een onverwachte fout opgetreden.\n\n{val}\n\nLogbestand:\n{LOG_FILE}")
        except Exception:
            pass

    def _style(self):
        # Moderne Studio-interface: rustig, contrastrijk en consistent.
        self.palette = {
            "bg": "#f4f7fb", "surface": "#ffffff", "surface2": "#eef3f8",
            "navy": "#0f2742", "blue": "#1f6fd1", "blue2": "#1758a7",
            "text": "#15263b", "muted": "#66788b", "line": "#dce5ee",
            "green": "#0b8b6f", "danger": "#b42318", "viewer": "#3d4652"
        }
        self.configure(bg=self.palette["bg"])
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TFrame", background=self.palette["bg"])
        style.configure("TLabel", background=self.palette["bg"], foreground=self.palette["text"], font=("Segoe UI", 9))
        style.configure("Card.TFrame", background=self.palette["surface"], relief="flat")
        style.configure("Card.TLabel", background=self.palette["surface"], foreground=self.palette["text"])
        style.configure("Header.TLabel", background=self.palette["navy"], foreground="#ffffff", font=("Segoe UI Semibold", 18))
        style.configure("SubHeader.TLabel", background=self.palette["navy"], foreground="#c8d7e8", font=("Segoe UI", 9))
        style.configure("Toolbar.TButton", padding=(11, 8), font=("Segoe UI", 9), relief="flat", borderwidth=0,
                        background="#f3f6fa", foreground="#27425f")
        style.map("Toolbar.TButton", background=[("active", "#e4edf7"), ("pressed", "#d7e4f2")])
        style.configure("Primary.TButton", padding=(15, 9), font=("Segoe UI Semibold", 10), foreground="#ffffff",
                        background=self.palette["blue"], borderwidth=0)
        style.map("Primary.TButton", background=[("active", self.palette["blue2"]), ("pressed", "#124d95")])
        style.configure("Accent.TButton", padding=(14, 9), font=("Segoe UI Semibold", 10), foreground="#ffffff",
                        background=self.palette["green"], borderwidth=0)
        style.map("Accent.TButton", background=[("active", "#08735c")])
        style.configure("ToolGroup.TLabelframe", background=self.palette["surface"], relief="solid", borderwidth=1,
                        bordercolor=self.palette["line"])
        style.configure("ToolGroup.TLabelframe.Label", background=self.palette["surface"], foreground="#63788f",
                        font=("Segoe UI Semibold", 8))
        style.configure("Status.TLabel", background=self.palette["surface"], foreground=self.palette["muted"])
        style.configure("Hero.TLabel", background=self.palette["surface"], foreground=self.palette["navy"], font=("Segoe UI Semibold", 30))
        style.configure("HeroSub.TLabel", background=self.palette["surface"], foreground=self.palette["muted"], font=("Segoe UI", 11))
        style.configure("Section.TLabel", background=self.palette["surface"], foreground="#20364e", font=("Segoe UI Semibold", 12))
        style.configure("Chip.TLabel", background="#eaf2fd", foreground="#275b9a", font=("Segoe UI Semibold", 8), padding=(8,4))
        style.configure("Soft.TButton", padding=(10, 7), font=("Segoe UI", 9), foreground="#24415f", background="#edf3f9", borderwidth=0)
        style.map("Soft.TButton", background=[("active", "#dfeaf5")])
        style.configure("Success.TButton", padding=(12, 8), font=("Segoe UI Semibold", 9), foreground="#ffffff", background=self.palette["green"], borderwidth=0)
        style.map("Success.TButton", background=[("active", "#08745a")])
        style.configure("TNotebook", background=self.palette["bg"], borderwidth=0, tabmargins=(0, 2, 0, 0))
        style.configure("TNotebook.Tab", padding=(16, 9), font=("Segoe UI", 9), background="#e7edf4", foreground="#53687f")
        style.map("TNotebook.Tab", background=[("selected", "#ffffff"), ("active", "#f3f7fb")],
                  foreground=[("selected", self.palette["navy"])])
        style.configure("TEntry", padding=7, fieldbackground="#ffffff", foreground=self.palette["text"])
    def _menu(self):
        m = tk.Menu(self); self.config(menu=m)
        f = tk.Menu(m, tearoff=0); m.add_cascade(label="Bestand", menu=f)
        f.add_command(label="Openen...", command=self.open_pdf, accelerator="Ctrl+O")
        self.recent_menu = tk.Menu(f, tearoff=0)
        f.add_cascade(label="Recent geopend", menu=self.recent_menu)
        self._rebuild_recent_menu()
        f.add_separator()
        f.add_command(label="Opslaan", command=self.save, accelerator="Ctrl+S")
        f.add_command(label="Alles opslaan", command=self.save_all, accelerator="Ctrl+Alt+S")
        f.add_command(label="Opslaan als...", command=self.save_as, accelerator="Ctrl+Shift+S")
        f.add_command(label="Veilig als nieuwe versie opslaan...", command=self.save_new_verified_version)
        f.add_command(label="Beveiligde kopie opslaan...", command=self.save_encrypted)
        f.add_command(label="Huidige pagina exporteren...", command=self.export_page)
        f.add_command(label="PDF maken van afbeeldingen...", command=self.create_pdf_from_images)
        f.add_separator(); f.add_command(label="Printen", command=self.print_pdf, accelerator="Ctrl+P")
        f.add_separator(); f.add_command(label="Documenteigenschappen", command=self.document_properties)
        f.add_command(label="Metadata bewerken...", command=self.edit_metadata)
        f.add_command(label="Huidig document sluiten", command=self.close_current_tab, accelerator="Ctrl+W")
        f.add_command(label="Laatst gesloten document heropenen", command=self.reopen_last_closed, accelerator="Ctrl+Shift+T")
        f.add_command(label="Alle documenten sluiten", command=self.close_all_tabs, accelerator="Ctrl+Shift+W")
        f.add_separator()
        f.add_command(label="Veiligheidskopie van huidig document...", command=self.make_manual_backup)
        f.add_command(label="Automatische veiligheidskopieën beheren...", command=self.manage_backups)
        f.add_separator(); f.add_command(label="Afsluiten", command=self.on_close)

        b = tk.Menu(m, tearoff=0); m.add_cascade(label="Bewerken", menu=b)
        b.add_command(label="Ongedaan maken", command=self.undo_edit, accelerator="Ctrl+Z")
        b.add_command(label="Opnieuw uitvoeren", command=self.redo_edit, accelerator="Ctrl+Y")
        b.add_separator()
        b.add_command(label="Geselecteerde tekst kopiëren", command=self.copy_selected_text, accelerator="Ctrl+C")
        b.add_command(label="Huidige paginatekst kopiëren", command=self.copy_current_page_text, accelerator="Ctrl+Shift+C")
        b.add_separator()
        b.add_command(label="Bestaande tekst vervangen...", command=self.replace_existing_text, accelerator="Ctrl+H")
        b.add_command(label="Geselecteerde tekst vervangen...", command=self.replace_mouse_selection, accelerator="F2")
        b.add_command(label="Geselecteerde tekst verwijderen...", command=self.delete_mouse_selection, accelerator="Delete")
        b.add_command(label="Hoofdstukken opnieuw nummeren...", command=lambda: open_heading_numbers(self))
        b.add_command(label="Geselecteerd gebied definitief zwart maken...", command=self.redact_mouse_selection)
        b.add_command(label="Vertrouwelijke tekst overal verwijderen...", command=self.redact_search_everywhere)
        b.add_command(label="Bestaande tekst verwijderen...", command=self.remove_existing_text)
        b.add_separator(); b.add_command(label="Pagina draaien", command=self.rotate_page)
        b.add_command(label="Pagina verwijderen", command=self.delete_page)
        b.add_command(label="Pagina omhoog", command=lambda: self.move_page(-1))
        b.add_command(label="Pagina omlaag", command=lambda: self.move_page(1))
        b.add_command(label="Lege pagina invoegen", command=self.insert_blank_page)
        b.add_command(label="Pagina's uit andere PDF invoegen", command=self.insert_pdf_pages)
        b.add_separator(); b.add_command(label="PDF's samenvoegen", command=self.merge_pdfs)
        b.add_command(label="PDF splitsen", command=self.split_pdf)

        a = tk.Menu(m, tearoff=0); m.add_cascade(label="Annotaties", menu=a)
        a.add_command(label="Zoektekst markeren", command=self.highlight_text)
        a.add_command(label="Zoektekst onderstrepen", command=self.underline_text)
        a.add_command(label="Notitie plaatsen", command=self.add_note)
        a.add_command(label="Tekstvak plaatsen", command=self.add_textbox)
        a.add_command(label="Vrij tekenen", command=self.free_draw)
        a.add_separator()
        a.add_command(label="Afbeelding plaatsen", command=self.insert_image)
        a.add_command(label="Handtekening-afbeelding plaatsen", command=self.insert_signature_image)

        forms = tk.Menu(m, tearoff=0); m.add_cascade(label="Formulieren", menu=forms)
        forms.add_command(label="Formuliervelden bekijken/invullen", command=self.edit_form_fields)

        sig = tk.Menu(m, tearoff=0); m.add_cascade(label="Ondertekenen", menu=sig)
        sig.add_command(label="Visuele handtekening-afbeelding plaatsen", command=self.insert_signature_image)
        sig.add_separator()
        sig.add_command(label="Lokale integriteitscontrole maken (geen PDF-handtekening)...", command=self.digital_sign_pdf)
        sig.add_command(label="Lokale integriteitscontrole verifiëren...", command=self.verify_signed_pdf)
        sig.add_command(label="Testsleutel maken...", command=self.create_test_certificate_bundle)
        sig.add_separator()
        sig.add_command(label="PDF-handtekeningstructuur inspecteren (geen geldigheidscontrole)…",command=lambda:certificate_verify_pdf(self))
        if not edition.STORE:
            sig.add_command(label="Certificaathandtekening: nog niet beschikbaar…",command=lambda:certificate_sign_pdf(self))

        o = tk.Menu(m, tearoff=0); m.add_cascade(label="OCR", menu=o)
        o.add_command(label="OCR huidige pagina", command=self.ocr_current_page)
        o.add_command(label="OCR hele document naar tekst", command=self.ocr_document_to_text)
        o.add_command(label="OCR hele document naar doorzoekbare PDF", command=self.ocr_document_to_searchable_pdf)
        o.add_command(label="Meerdere PDF's OCR'en met rapport...", command=self.ocr_batch)
        o.add_command(label="Slimme OCR-controle van document", command=self.ocr_analyze_document)
        o.add_command(label="OCR-resultaat controleren...", command=self.ocr_review_report)
        o.add_command(label="OCR-woorden corrigeren...", command=self.ocr_edit_words)
        o.add_command(label="Blijvende OCR-wachtrij...", command=self.open_ocr_queue)
        o.add_command(label="Zoeken in PDF-archief...", command=self.open_archive)
        o.add_separator()
        o.add_command(label="OCR-instellingen...", command=self.ocr_settings_dialog)
        o.add_command(label="OCR-status en talen", command=self.ocr_status)

        v = tk.Menu(m, tearoff=0); m.add_cascade(label="Beeld", menu=v)
        v.add_command(label="Passend", command=self.fit_page)
        v.add_command(label="Paginabreedte", command=self.fit_width)
        v.add_command(label="Zoom in", command=self.zoom_in)
        v.add_command(label="Zoom uit", command=self.zoom_out)
        v.add_command(label="Zoom 100%", command=self.zoom_100, accelerator="Ctrl+0")
        v.add_separator()
        v.add_command(label="Volledig scherm", command=self.toggle_fullscreen, accelerator="F11")

        read = tk.Menu(m, tearoff=0); m.add_cascade(label="Lezen", menu=read)
        read.add_command(label="Huidige pagina voorlezen", command=self.read_current_page, accelerator="Ctrl+Shift+R")
        read.add_command(label="Voorlezen stoppen", command=self.stop_read_aloud, accelerator="Esc")

        x = tk.Menu(m, tearoff=0); m.add_cascade(label="Extra", menu=x)
        x.add_command(label="Watermerk toevoegen...", command=self.add_watermark)
        x.add_command(label="Paginanummers toevoegen...", command=self.add_page_numbers)
        x.add_separator()
        x.add_command(label="Pagina's exporteren als PNG...", command=self.export_pages_as_images)
        x.add_command(label="Tekst uit PDF exporteren...", command=self.export_text)
        x.add_separator()
        x.add_command(label="PDF optimaliseren / verkleinen...", command=self.optimize_pdf)
        x.add_command(label="PDF/A-2b maken en valideren (extra tools)...", command=self.export_pdfa_validated)
        x.add_separator()
        x.add_command(label="Documentcontrole...", command=self.document_health_check)
        x.add_command(label="Documentintegriteit (SHA-256)...", command=self.document_integrity_report)
        x.add_command(label="Twee PDF's vergelijken...", command=self.compare_two_pdfs)
        x.add_command(label="Integriteitsreferentie bewaren...", command=self.save_integrity_reference)
        x.add_command(label="Integriteit vergelijken...", command=self.verify_integrity_reference)
        x.add_command(label="Huidige paginatekst kopiëren", command=self.copy_current_page_text, accelerator="Ctrl+Shift+C")
        x.add_command(label="Ga naar pagina...", command=self.goto_page_dialog, accelerator="Ctrl+G")
        x.add_command(label="Recente lijst wissen", command=self.clear_recent)

        h = tk.Menu(m, tearoff=0); m.add_cascade(label="Help", menu=h)
        h.add_command(label="OCR-status", command=self.ocr_status)
        h.add_command(label="Kantoorcontrole: OCR en PDF/A", command=self.office_prerequisites)
        h.add_command(label="PDF-bestanden koppelen aan ABEL PDF Pro", command=self.open_pdf_association)
        h.add_command(label="Systeemcontrole", command=self.system_check)
        h.add_command(label="Professionele PDF-preflight", command=self.professional_preflight)
        h.add_command(label="Support-/diagnoserapport maken...", command=self.create_support_report)
        h.add_separator()
        h.add_command(label="Licentie en broncode...", command=lambda: edition.show_licence(self))
        h.add_command(label="Privacyverklaring", command=lambda: edition.open_url(edition.PRIVACY_URL))
        h.add_command(label="Over", command=lambda: messagebox.showinfo(APP_NAME, f"{APP_NAME} {VERSION}\nProfessionele PDF-reader/editor met tekstbewerking, Undo/Redo, OCR, visuele documentvergelijking, veilige opslag en PDF-preflight.\n\nVrije software onder de AGPL-3.0; zie Help > Licentie en broncode."))

    def _ui(self):
        p = self.palette
        # Bovenbalk: minder druk, duidelijk merk en snelle hoofdfuncties.
        header = tk.Frame(self, bg=p["navy"], height=76)
        header.pack(fill="x")
        header.pack_propagate(False)
        brand = tk.Frame(header, bg=p["navy"])
        brand.pack(side="left", fill="y", padx=(22, 12))
        tk.Label(brand, text="ABEL", bg=p["navy"], fg="#7fc1ff", font=("Segoe UI Semibold", 11)).pack(anchor="w", pady=(10, 0))
        tk.Label(brand, text="PDF PRO", bg=p["navy"], fg="white", font=("Segoe UI Semibold", 20)).pack(anchor="w")

        head_actions = tk.Frame(header, bg=p["navy"])
        head_actions.pack(side="left", fill="y", padx=16)
        for text, cmd in (("Open PDF", self.open_pdf), ("OCR", self.ocr_current_page), ("Samenvoegen", self.merge_pdfs)):
            tk.Button(head_actions, text=text, command=cmd, bg="#17395d", fg="#eaf3fb", activebackground="#214c77",
                      activeforeground="white", relief="flat", bd=0, padx=14, pady=7, font=("Segoe UI Semibold", 9),
                      cursor="hand2").pack(side="left", padx=4, pady=20)

        right_head = tk.Frame(header, bg=p["navy"])
        right_head.pack(side="right", fill="y", padx=18)
        tk.Label(right_head, text="STUDIO OCR", bg="#1d4e7d", fg="white", font=("Segoe UI Semibold", 8), padx=11, pady=4).pack(anchor="e", pady=(12,2))
        tk.Label(right_head, text=f"v{VERSION}", bg=p["navy"], fg="#b9ccdf", font=("Segoe UI", 8)).pack(anchor="e")
        tk.Frame(self, bg="#3186da", height=3).pack(fill="x")

        # Compacte ribbon in twee visuele zones zodat de app ook op kleinere schermen rustig blijft.
        ribbon = tk.Frame(self, bg=p["surface"], highlightthickness=1, highlightbackground=p["line"])
        ribbon.pack(fill="x", padx=10, pady=(10, 7))
        left = ttk.Frame(ribbon, style="Card.TFrame", padding=(8, 7))
        left.pack(side="left", fill="x", expand=True)

        ttk.Button(left, text="Openen", command=self.open_pdf, style="Primary.TButton").pack(side="left", padx=(0,5))
        ttk.Button(left, text="Opslaan", command=self.save, style="Toolbar.TButton").pack(side="left", padx=2)
        ttk.Button(left, text="Printen", command=self.print_pdf, style="Toolbar.TButton").pack(side="left", padx=2)
        ttk.Separator(left, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Button(left, text="◀", width=3, command=self.prev_page, style="Toolbar.TButton").pack(side="left", padx=1)
        ttk.Button(left, text="▶", width=3, command=self.next_page, style="Toolbar.TButton").pack(side="left", padx=1)
        ttk.Button(left, text="−", width=3, command=self.zoom_out, style="Toolbar.TButton").pack(side="left", padx=1)
        ttk.Button(left, text="+", width=3, command=self.zoom_in, style="Toolbar.TButton").pack(side="left", padx=1)
        ttk.Button(left, text="Passend", command=self.fit_page, style="Toolbar.TButton").pack(side="left", padx=2)
        ttk.Button(left, text="Breedte", command=self.fit_width, style="Toolbar.TButton").pack(side="left", padx=2)
        ttk.Separator(left, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Button(left, text="Markeren", command=self.highlight_text, style="Toolbar.TButton").pack(side="left", padx=2)
        ttk.Button(left, text="Notitie", command=self.add_note, style="Toolbar.TButton").pack(side="left", padx=2)
        ttk.Button(left, text="Tekenen", command=self.free_draw, style="Toolbar.TButton").pack(side="left", padx=2)
        ttk.Button(left, text="PDF doorzoekbaar maken", command=self.ocr_document_to_searchable_pdf, style="Accent.TButton").pack(side="left", padx=(5,2))

        quick = tk.Frame(ribbon, bg=p["surface"], padx=10, pady=8)
        quick.pack(side="right")
        tk.Label(quick, text="Zoeken in document", bg=p["surface"], fg=p["muted"], font=("Segoe UI", 8)).pack(anchor="w")
        qrow = tk.Frame(quick, bg=p["surface"]); qrow.pack()
        self.quick_search = tk.StringVar()
        qe = ttk.Entry(qrow, textvariable=self.quick_search, width=23)
        qe.pack(side="left", padx=(0,4)); qe.bind("<Return>", lambda e: self.quick_search_document())
        ttk.Button(qrow, text="Zoek", command=self.quick_search_document, style="Toolbar.TButton").pack(side="left")
        ttk.Button(qrow, text="Vorige", command=lambda: self.search_nav(-1)).pack(side="left")
        ttk.Button(qrow, text="Volgende", command=lambda: self.search_nav(1)).pack(side="left")

        pagebar = tk.Frame(self, bg=p["surface"], highlightthickness=1, highlightbackground=p["line"])
        pagebar.pack(fill="x", padx=10, pady=(0, 7))
        inner = ttk.Frame(pagebar, style="Card.TFrame", padding=(9, 5)); inner.pack(fill="x")
        ttk.Label(inner, text="Pagina", style="Card.TLabel").pack(side="left")
        self.page_entry = tk.StringVar()
        e = ttk.Entry(inner, textvariable=self.page_entry, width=6, justify="center")
        e.pack(side="left", padx=(6,2)); e.bind("<Return>", lambda x: self.goto_page())
        self.page_var = tk.StringVar(value="- / -")
        ttk.Label(inner, textvariable=self.page_var, style="Card.TLabel").pack(side="left", padx=(2,14))
        ttk.Button(inner, text="Draaien", command=self.rotate_page, style="Toolbar.TButton").pack(side="left", padx=2)
        ttk.Button(inner, text="Watermerk", command=self.add_watermark, style="Toolbar.TButton").pack(side="left", padx=2)
        ttk.Button(inner, text="Export", command=self.export_pages_as_images, style="Toolbar.TButton").pack(side="left", padx=2)
        ttk.Button(inner, text="Handtekening", command=self.insert_signature_image, style="Toolbar.TButton").pack(side="left", padx=2)
        self.doc_state_var = tk.StringVar(value="Geen document geopend")
        ttk.Label(inner, textvariable=self.doc_state_var, style="Card.TLabel").pack(side="right", padx=(10,4))
        ttk.Button(inner, text="Eigenschappen", command=self.document_properties, style="Toolbar.TButton").pack(side="right", padx=2)

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=10, pady=(0,7))
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self.refresh_status())
        # Extra Windows-veiligheid: zorg dat een klik op een tab altijd de gekozen tab activeert.
        self.nb.bind("<Button-1>", self._notebook_click_fix, add="+")
        self.nb.bind("<Button-3>", self._tab_context_menu, add="+")
        self.nb.bind("<Button-2>", self._middle_close_tab, add="+")

        bot = tk.Frame(self, bg=p["surface"], highlightthickness=1, highlightbackground=p["line"])
        bot.pack(fill="x", padx=10, pady=(0,10))
        bi = ttk.Frame(bot, style="Card.TFrame", padding=(10,5)); bi.pack(fill="x")
        self.status = tk.StringVar(value="Gereed")
        ttk.Label(bi, textvariable=self.status, style="Status.TLabel").pack(side="left", fill="x", expand=True)
        self.search_var = tk.StringVar()
        ttk.Label(bi, textvariable=self.search_var, style="Status.TLabel").pack(side="right", padx=12)
        self.zoom_var = tk.StringVar()
        ttk.Label(bi, textvariable=self.zoom_var, style="Status.TLabel").pack(side="right")


    def _notebook_click_fix(self, event):
        """Fallback voor Windows/Tk: activeer de tab onder de muis expliciet."""
        try:
            idx = self.nb.index(f"@{event.x},{event.y}")
            self.nb.select(idx)
            self.after_idle(self.refresh_status)
        except Exception:
            pass

    def _keys(self):
        bindings = [
            ("<Control-o>", self.open_pdf), ("<Control-f>", self.search), ("<Control-p>", self.print_pdf),
            ("<Control-plus>", self.zoom_in), ("<Control-minus>", self.zoom_out), ("<Prior>", self.prev_page),
            ("<Next>", self.next_page), ("<Control-s>", self.save), ("<Control-Alt-s>", self.save_all), ("<Control-Shift-S>", self.save_as), ("<Control-w>", self.close_current_tab), ("<Control-h>", self.replace_existing_text), ("<F2>", self.replace_mouse_selection), ("<Control-Shift-w>", self.close_all_tabs), ("<Control-z>", self.undo_edit), ("<Control-y>", self.redo_edit), ("<F11>", self.toggle_fullscreen), ("<Control-Shift-r>", self.read_current_page), ("<Control-Key-0>", self.zoom_100), ("<Control-g>", self.goto_page_dialog), ("<Control-c>", self.copy_selected_text), ("<Control-Shift-C>", self.copy_current_page_text), ("<Control-Shift-t>", self.reopen_last_closed), ("<Escape>", self.stop_active_tool)
        ]
        for seq, fn in bindings:
            self.bind_all(seq, lambda e, f=fn: f())
        self.bind_all('<Delete>', self.delete_mouse_selection, add='+')

    def first_run_pdf_association(self):
        """Vraag één keer zichtbaar of ABEL PDF Pro voor .pdf geregistreerd moet worden."""
        if self.settings.get("pdf_association_prompted"):
            return
        win = tk.Toplevel(self)
        win.title("PDF-bestanden koppelen")
        win.geometry("560x330")
        win.resizable(False, False)
        win.transient(self)
        # Niet modaal maken: een verborgen/achterliggend dialoogvenster mag de hoofdinterface nooit blokkeren.
        win.configure(bg="#f4f7fb")
        win.protocol("WM_DELETE_WINDOW", lambda: self.defer_pdf_association(win))
        try:
            win.lift()
            win.focus_force()
        except Exception:
            pass
        top = tk.Frame(win, bg="#123b69", height=88)
        top.pack(fill="x"); top.pack_propagate(False)
        tk.Label(top, text="ABEL PDF PRO", bg="#123b69", fg="white", font=("Segoe UI Semibold", 19)).pack(anchor="w", padx=24, pady=(16,0))
        tk.Label(top, text="PDF-bestanden openen met ABEL PDF Pro", bg="#123b69", fg="#d8e7f7", font=("Segoe UI", 10)).pack(anchor="w", padx=24)
        body = tk.Frame(win, bg="white", padx=24, pady=20)
        body.pack(fill="both", expand=True, padx=14, pady=14)
        tk.Label(body, text="Wil je PDF-bestanden voortaan met ABEL PDF Pro openen?", bg="white", fg="#172033", font=("Segoe UI Semibold", 12), wraplength=480, justify="left").pack(anchor="w")
        tk.Label(body, text="Windows vraagt mogelijk nog één keer om ABEL PDF Pro bij .pdf te bevestigen.", bg="white", fg="#607086", font=("Segoe UI", 9), wraplength=480, justify="left").pack(anchor="w", pady=(8,18))
        buttons=tk.Frame(body,bg="white"); buttons.pack(fill="x")
        tk.Button(buttons, text="PDF KOPPELEN", command=lambda: self.open_pdf_association(win), bg="#1967d2", fg="white", activebackground="#1557b0", activeforeground="white", relief="flat", bd=0, padx=22, pady=10, font=("Segoe UI Semibold",10), cursor="hand2").pack(side="left")
        tk.Button(buttons, text="Later", command=lambda: self.defer_pdf_association(win), bg="#eef2f7", fg="#33465c", activebackground="#e1e7ef", relief="flat", bd=0, padx=20, pady=10, font=("Segoe UI",10), cursor="hand2").pack(side="left", padx=10)

    def defer_pdf_association(self, window):
        self.settings["pdf_association_prompted"] = True
        save_settings(self.settings)
        try:
            window.destroy()
        except Exception:
            pass

    def open_pdf_association(self, window=None):
        self.settings["pdf_association_prompted"] = True
        save_settings(self.settings)
        try:
            os.startfile("ms-settings:defaultapps")
            self.status.set("Windows-instellingen voor PDF-koppeling geopend.")
        except Exception as e:
            messagebox.showerror("PDF koppelen", f"De Windows-instellingen konden niet worden geopend.\n\n{e}")
        finally:
            if window:
                try: window.destroy()
                except Exception: pass

    def check_recovery_files(self):
        try:
            os.makedirs(RECOVERY_DIR, exist_ok=True)
            candidates = [os.path.join(RECOVERY_DIR, n) for n in os.listdir(RECOVERY_DIR) if n.endswith(".pdf")]
            if not candidates:
                return
            candidates.sort(key=os.path.getmtime, reverse=True)
            answer = messagebox.askyesnocancel(
                "Herstelbestand gevonden",
                f"ABEL PDF Pro heeft {len(candidates)} herstelbestand(en) gevonden.\n\n"
                "Ja = nieuwste openen\nNee = oude herstelbestanden verwijderen\nAnnuleren = later beslissen"
            )
            if answer is True:
                self.load_pdf(candidates[0])
                self.status.set("Herstelbestand geopend. Sla het onder een nieuwe naam op als het klopt.")
            elif answer is False:
                removed = 0
                for rp in candidates:
                    for fp in (rp, rp + ".json", rp + ".tmp", rp + ".json.tmp"):
                        try:
                            if os.path.exists(fp):
                                os.remove(fp)
                        except Exception:
                            pass
                    removed += 1
                self.status.set(f"{removed} herstelbestand(en) verwijderd.")
        except Exception:
            pass

    def show_welcome(self):
        if self.tabs:
            return
        p = self.palette
        f = ttk.Frame(self.nb, padding=0)
        self.nb.add(f, text="Start")
        self.tabs[str(f)] = None

        hero = tk.Frame(f, bg=p["navy"], padx=34, pady=30)
        hero.pack(fill="x", padx=18, pady=(18,10))
        left = tk.Frame(hero, bg=p["navy"]); left.pack(side="left", fill="both", expand=True)
        tk.Label(left, text="WERK SLIMMER MET PDF", bg=p["navy"], fg="#7fc1ff", font=("Segoe UI Semibold", 9)).pack(anchor="w")
        tk.Label(left, text="ABEL PDF Pro", bg=p["navy"], fg="white", font=("Segoe UI Semibold", 31)).pack(anchor="w", pady=(2,4))
        tk.Label(left, text="Lezen, bewerken, OCR, ordenen en exporteren — sneller, veiliger en overzichtelijker.",
                 bg=p["navy"], fg="#c9d8e7", font=("Segoe UI", 11)).pack(anchor="w", pady=(0,18))
        buttons = tk.Frame(left, bg=p["navy"]); buttons.pack(anchor="w")
        tk.Button(buttons, text="PDF OPENEN", command=self.open_pdf, bg=p["blue"], fg="white", activebackground=p["blue2"], activeforeground="white",
                  relief="flat", bd=0, padx=24, pady=11, font=("Segoe UI Semibold",10), cursor="hand2").pack(side="left")
        tk.Button(buttons, text="SLIMME OCR", command=self.ocr_analyze_document, bg="#17395d", fg="#e8f3ff", activebackground="#214c77",
                  activeforeground="white", relief="flat", bd=0, padx=20, pady=11, font=("Segoe UI Semibold",9), cursor="hand2").pack(side="left", padx=8)

        badge = tk.Frame(hero, bg="#17395d", padx=24, pady=20)
        badge.pack(side="right", padx=(28,0))
        tk.Label(badge, text="STUDIO", bg="#17395d", fg="#7fc1ff", font=("Segoe UI Semibold",9)).pack()
        tk.Label(badge, text="OCR", bg="#17395d", fg="white", font=("Segoe UI Semibold",28)).pack()
        tk.Label(badge, text="SMART", bg="#17395d", fg="#d8e6f3", font=("Segoe UI Semibold",9)).pack()
        tk.Label(badge, text=f"versie {VERSION}", bg="#17395d", fg="#9fb7cd", font=("Segoe UI",8)).pack(pady=(6,0))

        strip = tk.Frame(f, bg="#e9f2fd", padx=18, pady=9)
        strip.pack(fill="x", padx=18, pady=(0,10))
        tk.Label(strip, text="✓ Lokaal op je pc     ✓ Slimme OCR     ✓ Alles opslaan     ✓ Herstelbeheer     ✓ PDF-koppeling",
                 bg="#e9f2fd", fg="#2a5d96", font=("Segoe UI Semibold",8)).pack(anchor="w")

        content = tk.Frame(f, bg=p["bg"]); content.pack(fill="both", expand=True, padx=18, pady=(0,18))
        actions = tk.Frame(content, bg=p["bg"]); actions.pack(side="left", fill="both", expand=True, padx=(0,8))
        recent_box = tk.Frame(content, bg=p["surface"], padx=18, pady=16, highlightthickness=1, highlightbackground=p["line"])
        recent_box.pack(side="right", fill="both", expand=True, padx=(8,0))

        tk.Label(actions, text="Snelle acties", bg=p["bg"], fg="#20364e", font=("Segoe UI Semibold",12)).pack(anchor="w", pady=(0,8))
        grid = tk.Frame(actions, bg=p["bg"]); grid.pack(fill="x")
        cards = [
            ("Slimme OCR", "Analyseer het document en herken alleen pagina's die OCR nodig hebben.", self.ocr_analyze_document, "#eaf4ff"),
            ("Doorzoekbare PDF", "Maak scans doorzoekbaar met een onzichtbare tekstlaag.", self.ocr_document_to_searchable_pdf, "#edf8f4"),
            ("PDF samenvoegen", "Combineer meerdere PDF-bestanden tot één document.", self.merge_pdfs, "#f5f0ff"),
            ("PDF van afbeeldingen", "Maak een nieuwe PDF van JPG- en PNG-bestanden.", self.create_pdf_from_images, "#fff5e9"),
            ("Watermerk", "Voeg een eigen tekstwatermerk toe aan je document.", self.add_watermark, "#fff1f1"),
            ("Documentcontrole", "Controleer scans, tekst, afbeeldingen, grootte en metadata van je PDF.", self.document_health_check, "#eef3f8"),
        ]
        for idx, (title, desc, cmd, tint) in enumerate(cards):
            card = tk.Frame(grid, bg=p["surface"], padx=15, pady=13, highlightthickness=1, highlightbackground=p["line"])
            card.grid(row=idx//2, column=idx%2, sticky="nsew", padx=(0 if idx%2==0 else 6, 0), pady=(0,6))
            icon = tk.Label(card, text="●", bg=tint, fg=p["blue"], font=("Segoe UI",10), padx=7, pady=3)
            icon.pack(anchor="w", pady=(0,7))
            tk.Label(card, text=title, bg=p["surface"], fg="#1c3550", font=("Segoe UI Semibold",10)).pack(anchor="w")
            tk.Label(card, text=desc, bg=p["surface"], fg=p["muted"], font=("Segoe UI",8), wraplength=270, justify="left").pack(anchor="w", pady=(4,10))
            tk.Button(card, text="Open", command=cmd, bg="#f0f5fa", fg="#285a8f", activebackground="#e3edf7",
                      relief="flat", bd=0, padx=12, pady=6, cursor="hand2").pack(anchor="w")
        grid.grid_columnconfigure(0, weight=1); grid.grid_columnconfigure(1, weight=1)

        tk.Label(recent_box, text="Recente documenten", bg=p["surface"], fg="#20364e", font=("Segoe UI Semibold",12)).pack(anchor="w", pady=(0,10))
        recent = [pth for pth in self.settings.get("recent", []) if os.path.exists(pth)][:8]
        if not recent:
            tk.Label(recent_box, text="Nog geen recente documenten", bg=p["surface"], fg="#718196", font=("Segoe UI Semibold",9)).pack(anchor="w")
            tk.Label(recent_box, text="Open je eerste PDF; daarna staat hij hier automatisch klaar.", bg=p["surface"], fg="#96a2af",
                     font=("Segoe UI",8), wraplength=360, justify="left").pack(anchor="w", pady=(4,0))
        for pth in recent:
            row = tk.Frame(recent_box, bg=p["surface"]); row.pack(fill="x", pady=3)
            tk.Label(row, text="PDF", bg="#eaf1fb", fg="#2b5d98", font=("Segoe UI Semibold",7), padx=6, pady=3).pack(side="left", padx=(0,8))
            tk.Button(row, text=os.path.basename(pth), anchor="w", command=lambda x=pth: self.load_pdf(x),
                      bg=p["surface"], fg="#29435f", activebackground="#f3f6f9", relief="flat", bd=0,
                      font=("Segoe UI",9), cursor="hand2").pack(side="left", fill="x", expand=True)

    def current(self):
        val = self.tabs.get(self.nb.select())
        return val if isinstance(val, PdfTab) else None

    def update_tab_title(self, tab):
        try:
            title = os.path.basename(tab.path)[:34]
            if tab.modified:
                title += " *"
            self.nb.tab(tab.frame, text=title)
            self.refresh_status()
        except Exception:
            pass

    def _ask_save_if_modified(self, tab):
        if not tab or not tab.modified:
            return True
        answer = messagebox.askyesnocancel(
            "Wijzigingen opslaan",
            f"'{os.path.basename(tab.path)}' bevat niet-opgeslagen wijzigingen.\n\nWil je deze eerst opslaan?"
        )
        if answer is None:
            return False
        if answer:
            return bool(self.save(tab=tab))
        return True

    def close_current_tab(self):
        key = self.nb.select()
        tab = self.tabs.get(key)
        if tab is None:
            if key:
                try:
                    self.nb.forget(key)
                except Exception:
                    pass
                self.tabs.pop(key, None)
            if not self.tabs:
                self.show_welcome()
            return
        if not self._ask_save_if_modified(tab):
            return
        try:
            if tab.path and os.path.exists(tab.path):
                self._closed_documents.append(tab.path)
                self._closed_documents = self._closed_documents[-10:]
        except Exception:
            pass
        try:
            tab.cleanup()
        except Exception:
            pass
        try:
            self.nb.forget(tab.frame)
        except Exception:
            pass
        self.tabs.pop(str(tab.frame), None)
        if not self.tabs:
            self.show_welcome()
        self.refresh_status()

    def reopen_last_closed(self):
        """Heropen het laatst gesloten document."""
        while self._closed_documents:
            p = self._closed_documents.pop()
            if p and os.path.exists(p):
                self.load_pdf(p)
                self.status.set(f"Heropend: {os.path.basename(p)}")
                return True
        self.status.set("Er is geen gesloten document om te heropenen.")
        return False

    def _backup_dir(self):
        path = os.path.join(CONFIG_DIR, "backups")
        os.makedirs(path, exist_ok=True)
        return path

    def _automatic_backup_path(self, source):
        key = hashlib.sha1(os.path.abspath(source).encode("utf-8", "ignore")).hexdigest()[:12]
        stem = os.path.splitext(os.path.basename(source))[0]
        safe = "".join(c if c.isalnum() or c in " -_." else "_" for c in stem)[:60] or "document"
        return os.path.join(self._backup_dir(), f"{safe}_{key}_laatste.pdf")

    def make_manual_backup(self):
        t = self._require_pdf("Veiligheidskopie maken")
        if not t:
            return False
        initial = os.path.splitext(os.path.basename(t.path))[0] + "_backup.pdf"
        out = filedialog.asksaveasfilename(title="Veiligheidskopie opslaan", defaultextension=".pdf",
                                           initialfile=initial, filetypes=[("PDF", "*.pdf")])
        if not out:
            return False
        try:
            tmp = out + ".abeltmp.pdf"
            if os.path.exists(tmp):
                os.remove(tmp)
            full_save.write(t.doc, tmp, getattr(t, "password", None))
            os.replace(tmp, out)
            self.status.set(f"Veiligheidskopie gemaakt: {os.path.basename(out)}")
            messagebox.showinfo("Veiligheidskopie", f"De kopie is veilig opgeslagen.\n\n{out}")
            return True
        except Exception as e:
            messagebox.showerror("Veiligheidskopie", str(e))
            return False

    def manage_backups(self):
        """Bekijk, open, herstel of verwijder automatische veiligheidskopieën."""
        folder = self._backup_dir()
        win = tk.Toplevel(self); win.title("Automatische veiligheidskopieën")
        win.geometry("760x430"); win.transient(self)
        ttk.Label(win, text="Automatische veiligheidskopieën", style="Section.TLabel").pack(anchor="w", padx=14, pady=(14,4))
        ttk.Label(win, text="Open eerst een kopie om deze te controleren. Herstellen overschrijft nooit stilzwijgend een bestand.").pack(anchor="w", padx=14, pady=(0,10))
        frame=ttk.Frame(win); frame.pack(fill="both", expand=True, padx=14, pady=(0,10))
        lb=tk.Listbox(frame, font=("Segoe UI",10)); lb.pack(side="left", fill="both", expand=True)
        sb=ttk.Scrollbar(frame, orient="vertical", command=lb.yview); sb.pack(side="right", fill="y"); lb.configure(yscrollcommand=sb.set)
        files=[]
        def refresh():
            nonlocal files
            files=[]; lb.delete(0,"end")
            try:
                files=sorted((os.path.join(folder,n) for n in os.listdir(folder) if n.lower().endswith(".pdf")), key=os.path.getmtime, reverse=True)
            except Exception: files=[]
            for fp in files:
                try:
                    stamp=datetime.fromtimestamp(os.path.getmtime(fp)).strftime("%d-%m-%Y %H:%M")
                    size=os.path.getsize(fp)/(1024*1024)
                    lb.insert("end", f"{stamp}   {os.path.basename(fp)}   ({size:.1f} MB)")
                except Exception: lb.insert("end", os.path.basename(fp))
        def selected():
            sel=lb.curselection(); return files[sel[0]] if sel and sel[0] < len(files) else None
        def open_copy():
            fp=selected()
            if fp: self.load_pdf(fp)
        def restore_as():
            fp=selected()
            if not fp: return
            out=filedialog.asksaveasfilename(title="Veiligheidskopie herstellen als", defaultextension=".pdf", initialfile="hersteld_"+os.path.basename(fp), filetypes=[("PDF","*.pdf")])
            if not out: return
            try:
                shutil.copy2(fp,out); self.status.set(f"Hersteld: {os.path.basename(out)}"); messagebox.showinfo("Hersteld", f"De veiligheidskopie is hersteld als:\n\n{out}")
            except Exception as e: messagebox.showerror("Herstellen mislukt",str(e))
        def delete_copy():
            fp=selected()
            if fp and messagebox.askyesno("Veiligheidskopie verwijderen", f"Deze kopie verwijderen?\n\n{os.path.basename(fp)}"):
                try: os.remove(fp); refresh()
                except Exception as e: messagebox.showerror("Verwijderen mislukt",str(e))
        bar=ttk.Frame(win); bar.pack(fill="x", padx=14, pady=(0,14))
        ttk.Button(bar,text="Openen",command=open_copy).pack(side="left",padx=(0,6))
        ttk.Button(bar,text="Herstellen als...",command=restore_as).pack(side="left",padx=6)
        ttk.Button(bar,text="Verwijderen",command=delete_copy).pack(side="left",padx=6)
        ttk.Button(bar,text="Vernieuwen",command=refresh).pack(side="left",padx=6)
        ttk.Button(bar,text="Sluiten",command=win.destroy).pack(side="right")
        lb.bind("<Double-Button-1>", lambda e: open_copy())
        refresh(); win.lift(); win.focus_force()

    def create_support_report(self):
        """Maak een tekstbestand met systeeminfo en recente foutlogregels."""
        try:
            out = filedialog.asksaveasfilename(title="Support-/diagnoserapport opslaan", defaultextension=".txt",
                                               initialfile=f"ABEL_PDF_Pro_{VERSION}_diagnose.txt",
                                               filetypes=[("Tekstbestand", "*.txt")])
            if not out:
                return False
            lines = [
                f"ABEL PDF Pro {VERSION}",
                f"Datum/tijd: {datetime.now().isoformat(timespec='seconds')}",
                f"Windows/platform: {platform.platform()}",
                f"Python: {sys.version.split()[0]}",
                f"Architectuur: {platform.architecture()[0]}",
                f"Frozen EXE: {bool(getattr(sys, 'frozen', False))}",
                f"Configmap: {CONFIG_DIR}",
                f"Logbestand: {LOG_FILE}",
                f"Geopende PDF's: {len([v for v in self.tabs.values() if isinstance(v, PdfTab)])}",
                "", "Laatste logregels:"
            ]
            if os.path.exists(LOG_FILE):
                try:
                    lines.extend(Path(LOG_FILE).read_text(encoding="utf-8", errors="replace").splitlines()[-120:])
                except Exception as e:
                    lines.append(f"Log kon niet worden gelezen: {e}")
            else:
                lines.append("Nog geen foutlog aanwezig.")
            Path(out).write_text("\n".join(lines), encoding="utf-8")
            self.status.set("Diagnoserapport gemaakt.")
            messagebox.showinfo("Diagnoserapport", f"Rapport opgeslagen:\n\n{out}")
            return True
        except Exception as e:
            messagebox.showerror("Diagnoserapport", str(e))
            return False

    def _rebuild_recent_menu(self):
        menu = getattr(self, "recent_menu", None)
        if menu is None:
            return
        try:
            menu.delete(0, "end")
            recent = [p for p in self.settings.get("recent", []) if os.path.exists(p)][:10]
            if not recent:
                menu.add_command(label="Geen recente documenten", state="disabled")
                return
            for pth in recent:
                label = os.path.basename(pth)
                menu.add_command(label=label[:55], command=lambda x=pth: self.load_pdf(x))
            menu.add_separator()
            menu.add_command(label="Recente lijst wissen", command=self.clear_recent)
        except Exception:
            pass

    def save_all(self):
        docs = [v for v in self.tabs.values() if isinstance(v, PdfTab)]
        if not docs:
            return False
        ok = True
        saved = 0
        for tab in docs:
            if tab.modified:
                if self.save(tab=tab):
                    saved += 1
                else:
                    ok = False
                    break
        if ok:
            self.status.set(f"Alles opgeslagen ({saved} gewijzigd document(en)).")
        return ok

    def close_all_tabs(self):
        docs = [v for v in list(self.tabs.values()) if isinstance(v, PdfTab)]
        for tab in docs:
            if not self._ask_save_if_modified(tab):
                return False
        for key, tab in list(self.tabs.items()):
            if isinstance(tab, PdfTab):
                try:
                    tab.cleanup()
                except Exception:
                    pass
                try:
                    self.nb.forget(tab.frame)
                except Exception:
                    pass
                self.tabs.pop(key, None)
            elif tab is None:
                try:
                    self.nb.forget(key)
                except Exception:
                    pass
                self.tabs.pop(key, None)
        self.show_welcome()
        self.refresh_status()
        self.status.set("Alle documenten gesloten.")
        return True

    def add_recent(self, p):
        recent = self.settings.setdefault("recent", [])
        if p in recent: recent.remove(p)
        recent.insert(0, p); del recent[15:]
        save_settings(self.settings)
        self._rebuild_recent_menu()

    def open_pdf(self):
        p = filedialog.askopenfilename(filetypes=[("PDF-bestanden", "*.pdf")])
        if p: self.load_pdf(p)

    def load_pdf(self, p):
        try:
            target = os.path.normcase(os.path.abspath(p))
            for key, val in list(self.tabs.items()):
                if isinstance(val, PdfTab):
                    try:
                        if os.path.normcase(os.path.abspath(val.path)) == target:
                            self.nb.select(val.frame)
                            val.frame.focus_set()
                            self.status.set(f"Document was al geopend: {os.path.basename(p)}")
                            return val
                    except Exception:
                        pass
            for key, val in list(self.tabs.items()):
                if val is None:
                    try: self.nb.forget(key)
                    except Exception: pass
                    self.tabs.pop(key, None)
            t = PdfTab(self.nb, p, self)
            self.nb.add(t.frame, text=os.path.basename(p)[:36]); self.tabs[str(t.frame)] = t; self.nb.select(t.frame)
            self.add_recent(p); self.save_session(); self.after(120, t.render); self.update_tab_title(t); self.status.set(f"Geopend: {os.path.basename(p)}"); self.refresh_status()
            try:
                self.update_idletasks(); self.nb.select(t.frame); t.frame.focus_set()
            except Exception:
                pass
            return t
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Deze PDF kan niet worden geopend.\n\n{e}")
            return None

    def _require_pdf(self, action_name="deze functie"):
        """Geef het actieve PDF-tabblad terug; laat anders direct een PDF kiezen.

        Dit voorkomt 'dode' knoppen op het startscherm: een documentgebonden actie
        opent eerst een PDF en gaat daarna meteen verder met de gekozen functie.
        """
        t = self.current()
        if t:
            return t
        self.status.set(f"{action_name}: kies eerst een PDF...")
        p = filedialog.askopenfilename(
            title=f"{action_name} - kies een PDF",
            filetypes=[("PDF-bestanden", "*.pdf")]
        )
        if not p:
            self.status.set(f"{action_name} geannuleerd.")
            return None
        t = self.load_pdf(p)
        if not t:
            return None
        self.status.set(f"{action_name}: document geopend.")
        return t

    def _session_paths(self):
        """Geef alleen bestaande, geopende PDF-paden terug voor sessieherstel."""
        out = []
        for v in self.tabs.values():
            if isinstance(v, PdfTab) and v.path and os.path.exists(v.path) and v.path not in out:
                out.append(v.path)
        return out

    def save_session(self):
        self.settings["last_session"] = self._session_paths()
        save_settings(self.settings)

    def restore_last_session(self):
        if len(sys.argv) > 1:
            return
        paths = [p for p in self.settings.get("last_session", []) if os.path.exists(p)][:8]
        if not paths:
            return
        if not messagebox.askyesno("Vorige sessie", f"Wil je de vorige werksessie herstellen?\n\n{len(paths)} document(en) kunnen opnieuw worden geopend."):
            return
        for p in paths:
            self.load_pdf(p)
        self.status.set(f"Vorige sessie hersteld ({len(paths)} document(en)).")

    def toggle_fullscreen(self, event=None):
        self._fullscreen = not self._fullscreen
        try:
            self.attributes("-fullscreen", self._fullscreen)
            self.status.set("Volledig scherm aan — druk F11 om terug te gaan." if self._fullscreen else "Volledig scherm uit.")
        except Exception:
            self._fullscreen = False
        return "break" if event else None

    def stop_read_aloud(self, event=None):
        proc = getattr(self, "_speech_process", None)
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass
            self.status.set("Voorlezen gestopt.")
        self._speech_process = None
        return None

    def read_current_page(self, event=None):
        """Lees tekst van de huidige pagina voor met Windows' ingebouwde spraakmotor."""
        t = self.current()
        if not t:
            return
        try:
            text = page_text(t.doc[t.page_index]).strip()
            if not text:
                messagebox.showinfo("Voorlezen", "Op deze pagina is geen leesbare tekst gevonden.\n\nGebruik eerst OCR als dit een gescande pagina is.")
                return
            if os.name != "nt":
                messagebox.showinfo("Voorlezen", "Voorlezen gebruikt de ingebouwde Windows-spraakmotor en is beschikbaar in de Windows-versie.")
                return
            self.stop_read_aloud()
            # Tekst via stdin voorkomt problemen met quotes en commandolengte.
            ps = "$t=[Console]::In.ReadToEnd(); Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.Speak($t)"
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self._speech_process = subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
                stdin=subprocess.PIPE, text=True, creationflags=flags
            )
            self._speech_process.stdin.write(text)
            self._speech_process.stdin.close()
            self.status.set(f"Pagina {t.page_index+1} wordt voorgelezen…")
        except Exception as e:
            messagebox.showerror("Voorlezen", str(e))
        return "break" if event else None

    def refresh_status(self):
        t = self.current()
        if not t:
            self.page_var.set("- / -"); self.zoom_var.set(""); self.search_var.set("")
            if hasattr(self, "doc_state_var"):
                self.doc_state_var.set("Geen document geopend")
            return
        self.page_var.set(f"{t.page_index+1} / {t.page_count}")
        self.page_entry.set(str(t.page_index+1))
        self.zoom_var.set(("Breedte" if t.fit_mode == "width" else "Passend" if t.fit_mode == "page" else f"{int(t.zoom*100)}%") + "   ")
        self.search_var.set(f"Zoekresultaat {t.search_pos+1}/{len(t.search_hits)}" if t.search_hits else "")
        if hasattr(self, "doc_state_var"):
            self.doc_state_var.set(("Niet opgeslagen" if t.modified else "Opgeslagen") + f"  •  {t.page_count} pagina('s)")

    def goto_page(self):
        t = self.current()
        if not t: return
        try: n = int(self.page_entry.get())
        except Exception: return
        if 1 <= n <= t.page_count:
            t.page_index = n - 1; t.render(); self.refresh_status()

    def next_page(self):
        t = self.current()
        if t and t.page_index < t.page_count - 1:
            t.page_index += 1; t.render(); self.refresh_status()

    def prev_page(self):
        t = self.current()
        if t and t.page_index > 0:
            t.page_index -= 1; t.render(); self.refresh_status()

    def zoom_in(self):
        t = self.current()
        if t:
            t.zoom = min(5.0, t.effective_zoom() + .2); t.fit_mode = "custom"; t.render(); self.refresh_status()

    def zoom_out(self):
        t = self.current()
        if t:
            t.zoom = max(.25, t.effective_zoom() - .2); t.fit_mode = "custom"; t.render(); self.refresh_status()

    def fit_page(self):
        t = self.current()
        if t: t.fit_mode = "page"; t.render(); self.refresh_status()

    def fit_width(self):
        t = self.current()
        if t: t.fit_mode = "width"; t.render(); self.refresh_status()

    def zoom_100(self):
        t = self.current()
        if not t:
            return
        t.fit_mode = "custom"
        t.zoom = 1.0
        t.render()
        self.refresh_status()
        self.status.set("Zoom ingesteld op 100%.")

    def goto_page_dialog(self):
        t = self.current()
        if not t:
            messagebox.showinfo("Ga naar pagina", "Open eerst een PDF-document.")
            return
        n = simpledialog.askinteger("Ga naar pagina", f"Paginanummer (1-{t.page_count}):", initialvalue=t.page_index+1, minvalue=1, maxvalue=t.page_count, parent=self)
        if n:
            t.page_index = n - 1
            t.render()
            self.refresh_status()

    def copy_selected_text(self):
        t = self.current()
        if not t:
            return
        if not t.copy_selected_text():
            self.status.set("Selecteer eerst tekst met de muis; sleep over de gewenste woorden of regels.")

    def copy_current_page_text(self):
        t = self.current()
        if not t:
            messagebox.showinfo("Tekst kopiëren", "Open eerst een PDF-document.")
            return
        try:
            text = t.doc[t.page_index].get_text("text").strip()
            if not text:
                messagebox.showinfo("Tekst kopiëren", "Op deze pagina is geen selecteerbare tekst gevonden. Gebruik OCR als dit een scan is.")
                return
            self.clipboard_clear(); self.clipboard_append(text); self.update_idletasks()
            self.status.set(f"Tekst van pagina {t.page_index+1} naar het klembord gekopieerd.")
        except Exception as e:
            messagebox.showerror("Tekst kopiëren", str(e))

    def document_health_check(self):
        t = self.current()
        if not t:
            messagebox.showinfo("Documentcontrole", "Open eerst een PDF-document.")
            return
        try:
            pages=t.page_count; text_pages=0; scans=0; chars=0; images=0; links=0
            for i in range(pages):
                p=t.doc[i]
                txt=p.get_text("text").strip(); chars += len(txt)
                if len(txt) >= 20: text_pages += 1
                else: scans += 1
                try: images += len(p.get_images(full=True))
                except Exception: pass
                try: links += len(p.get_links())
                except Exception: pass
            size=os.path.getsize(t.path) if t.path and os.path.exists(t.path) else 0
            mb=size/(1024*1024)
            meta=t.doc.metadata or {}
            advice=[]
            if scans: advice.append(f"{scans} pagina('s) lijken scans; Slimme OCR kan nuttig zijn.")
            if mb > 50: advice.append("Dit is een groot bestand; optimaliseren kan opslag en laden versnellen.")
            if not advice: advice.append("Geen opvallende problemen gevonden.")
            messagebox.showinfo("Documentcontrole",
                f"Bestand: {os.path.basename(t.path) if t.path else 'Onbekend'}\n"
                f"Pagina's: {pages}\nBestandsgrootte: {mb:.1f} MB\n"
                f"Pagina's met tekst: {text_pages}\nWaarschijnlijke scans: {scans}\n"
                f"Teksttekens: {chars:,}\nAfbeeldingen: {images}\nLinks: {links}\n"
                f"Titel: {meta.get('title') or '-'}\nAuteur: {meta.get('author') or '-'}\n\n" + "\n".join(advice))
        except Exception as e:
            messagebox.showerror("Documentcontrole", str(e))

    def document_integrity_report(self):
        t = self.current()
        if not t:
            messagebox.showinfo("Documentintegriteit", "Open eerst een PDF-document.")
            return
        try:
            if not t.path or not os.path.exists(t.path):
                messagebox.showinfo("Documentintegriteit", "Sla het document eerst op om een bestandscontrole te maken.")
                return
            h = hashlib.sha256()
            with open(t.path, "rb") as f:
                for block in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(block)
            digest = h.hexdigest()
            st = os.stat(t.path)
            report = (
                f"ABEL PDF Pro {VERSION} - Documentintegriteit\n\n"
                f"Bestand: {t.path}\n"
                f"Grootte: {st.st_size:,} bytes\n"
                f"Pagina's: {t.page_count}\n"
                f"SHA-256: {digest}\n\n"
                "De SHA-256-waarde is een technische vingerafdruk. Als het bestand verandert, verandert normaal ook deze waarde. "
                "Dit is geen officiële digitale handtekening of certificaat.\n"
            )
            win=tk.Toplevel(self); win.title("Documentintegriteit"); win.geometry("760x360")
            box=tk.Text(win, wrap="word", font=("Consolas",10)); box.pack(fill="both",expand=True,padx=12,pady=(12,6)); box.insert("1.0",report); box.configure(state="disabled")
            bar=tk.Frame(win); bar.pack(fill="x",padx=12,pady=(0,12))
            def copy_hash():
                self.clipboard_clear(); self.clipboard_append(digest); self.update_idletasks(); self.status.set("SHA-256 naar klembord gekopieerd.")
            def save_report():
                out=filedialog.asksaveasfilename(title="Integriteitsrapport opslaan",defaultextension=".txt",filetypes=[("Tekstbestand","*.txt")],initialfile=os.path.basename(t.path)+"_integriteit.txt")
                if out:
                    with open(out,"w",encoding="utf-8") as f: f.write(report)
                    self.status.set("Integriteitsrapport opgeslagen.")
            tk.Button(bar,text="Kopieer SHA-256",command=copy_hash).pack(side="left")
            tk.Button(bar,text="Rapport opslaan...",command=save_report).pack(side="left",padx=8)
            tk.Button(bar,text="Sluiten",command=win.destroy).pack(side="right")
        except Exception as e:
            messagebox.showerror("Documentintegriteit", str(e))

    def _sha256_file(self, path):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1024 * 1024), b""):
                h.update(block)
        return h.hexdigest()

    def save_integrity_reference(self):
        t = self.current()
        if not t or not t.path or not os.path.exists(t.path):
            messagebox.showinfo("Integriteitsreferentie", "Open en sla eerst een PDF-document op.")
            return
        try:
            digest = self._sha256_file(t.path)
            out = filedialog.asksaveasfilename(title="Integriteitsreferentie bewaren", defaultextension=".abelhash", filetypes=[("ABEL integriteitsreferentie", "*.abelhash"), ("Alle bestanden", "*.*")], initialfile=os.path.basename(t.path)+".abelhash")
            if not out: return
            data = {"format":"ABEL-PDF-INTEGRITY-1", "file_name":os.path.basename(t.path), "sha256":digest, "size":os.path.getsize(t.path), "pages":t.page_count, "created":datetime.now().isoformat(timespec="seconds"), "note":"Technische integriteitsreferentie; geen digitale handtekening of certificaat."}
            with open(out,"w",encoding="utf-8") as f: json.dump(data,f,ensure_ascii=False,indent=2)
            self.status.set("Integriteitsreferentie bewaard.")
            messagebox.showinfo("Integriteitsreferentie", "Referentie opgeslagen. Bewaar dit .abelhash-bestand apart van de PDF als je later wilt controleren of de PDF exact gelijk is gebleven.")
        except Exception as e:
            messagebox.showerror("Integriteitsreferentie", str(e))

    def verify_integrity_reference(self):
        t = self.current()
        if not t or not t.path or not os.path.exists(t.path):
            messagebox.showinfo("Integriteit vergelijken", "Open eerst de PDF die je wilt controleren.")
            return
        ref = filedialog.askopenfilename(title="Kies de bewaarde integriteitsreferentie", filetypes=[("ABEL integriteitsreferentie", "*.abelhash"), ("Alle bestanden", "*.*")])
        if not ref: return
        try:
            with open(ref,"r",encoding="utf-8") as f: data=json.load(f)
            if data.get("format") != "ABEL-PDF-INTEGRITY-1" or not data.get("sha256"):
                raise ValueError("Dit is geen geldige ABEL-integriteitsreferentie.")
            current=self._sha256_file(t.path)
            expected=str(data.get("sha256","")).lower()
            same=(current.lower()==expected)
            details=(f"PDF: {os.path.basename(t.path)}\nReferentie voor: {data.get('file_name','-')}\nAangemaakt: {data.get('created','-')}\n\nVerwacht SHA-256:\n{expected}\n\nHuidig SHA-256:\n{current}\n\n")
            if same:
                messagebox.showinfo("Integriteit: GELIJK", details+"UITKOMST: De PDF is byte voor byte gelijk aan de bewaarde referentie.\n\nDit is een technische integriteitscontrole, geen officiële digitale handtekening.")
                self.status.set("Integriteitscontrole: GELIJK.")
            else:
                messagebox.showwarning("Integriteit: GEWIJZIGD", details+"UITKOMST: De PDF wijkt af van de bewaarde referentie.\n\nDit bewijst niet wie de wijziging heeft gedaan; het toont alleen dat de bestanden niet exact gelijk zijn.")
                self.status.set("Integriteitscontrole: GEWIJZIGD.")
        except Exception as e:
            messagebox.showerror("Integriteit vergelijken", str(e))


    def compare_two_pdfs(self):
        """Vergelijk twee PDF's zonder ze te wijzigen; rapporteer pagina- en tekstverschillen."""
        paths = filedialog.askopenfilenames(
            title="Kies precies twee PDF-bestanden om te vergelijken",
            filetypes=[("PDF", "*.pdf")],
        )
        if not paths:
            return
        if len(paths) != 2:
            messagebox.showwarning("PDF vergelijken", "Selecteer precies twee PDF-bestanden.")
            return
        import hashlib
        docs = []
        try:
            for p in paths:
                docs.append(fitz.open(p))
            a, b = docs
            max_pages = max(len(a), len(b))
            changed = []
            equal = []
            only_a = []
            only_b = []
            for i in range(max_pages):
                if i >= len(a):
                    only_b.append(i + 1); continue
                if i >= len(b):
                    only_a.append(i + 1); continue
                ta = (a[i].get_text("text") or "").replace("\r\n", "\n").strip()
                tb = (b[i].get_text("text") or "").replace("\r\n", "\n").strip()
                ha = hashlib.sha256(ta.encode("utf-8", "replace")).hexdigest()
                hb = hashlib.sha256(tb.encode("utf-8", "replace")).hexdigest()
                # v4.3: vergelijk daarnaast een gerenderde pagina. Zo worden ook
                # afbeeldingen en veel opmaakverschillen gevonden die tekstcontrole mist.
                ma = fitz.Matrix(1.0, 1.0)
                pa = a[i].get_pixmap(matrix=ma, alpha=False)
                pb = b[i].get_pixmap(matrix=ma, alpha=False)
                va = hashlib.sha256(pa.samples).hexdigest() if (pa.width, pa.height) == (pb.width, pb.height) else "SIZE-A"
                vb = hashlib.sha256(pb.samples).hexdigest() if (pa.width, pa.height) == (pb.width, pb.height) else "SIZE-B"
                (equal if (ha == hb and va == vb) else changed).append(i + 1)
            def fmt(nums):
                if not nums: return "geen"
                text = ", ".join(map(str, nums[:100]))
                return text + (" ..." if len(nums) > 100 else "")
            report = (
                f"ABEL PDF Pro {VERSION} - PDF vergelijking\n\n"
                f"A: {paths[0]}\nPagina's: {len(a)}\n\n"
                f"B: {paths[1]}\nPagina's: {len(b)}\n\n"
                f"Pagina's met gelijke uitgelezen tekst: {len(equal)}\n"
                f"Pagina's met tekstverschil: {fmt(changed)}\n"
                f"Alleen aanwezig in A: {fmt(only_a)}\n"
                f"Alleen aanwezig in B: {fmt(only_b)}\n\n"
                "v4.3 vergelijkt zowel uitgelezen tekst als een gerenderde pagina. "
                "Daardoor worden ook veel verschillen in afbeeldingen, scans en opmaak gevonden. "
                "Het is een praktische vergelijking, geen forensisch bewijs."
            )
            win = tk.Toplevel(self); win.title("PDF's vergelijken"); win.geometry("760x520")
            txt = tk.Text(win, wrap="word", padx=12, pady=12); txt.pack(fill="both", expand=True)
            txt.insert("1.0", report); txt.configure(state="disabled")
            bar = ttk.Frame(win); bar.pack(fill="x", padx=10, pady=8)
            def save_report():
                target = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Tekstbestand", "*.txt")], initialfile="ABEL_PDF_vergelijking.txt")
                if target:
                    Path(target).write_text(report, encoding="utf-8")
                    self.status.set(f"Vergelijkingsrapport opgeslagen: {target}")
            ttk.Button(bar, text="Rapport opslaan...", command=save_report).pack(side="left")
            ttk.Button(bar, text="Sluiten", command=win.destroy).pack(side="right")
            win.lift(); win.focus_force()
        except Exception as e:
            messagebox.showerror("PDF vergelijken", f"Vergelijken mislukt:\n{e}")
        finally:
            for d in docs:
                try: d.close()
                except Exception: pass

    def professional_preflight(self):
        """Praktische kantoor-preflight: signaleert kenmerken die extra controle verdienen."""
        t = self.current()
        if not t:
            messagebox.showinfo("PDF-preflight", "Open eerst een PDF-document.")
            return
        try:
            doc=t.doc; pages=len(doc); warnings=[]; info=[]
            encrypted = bool(getattr(doc, "needs_pass", False) or getattr(doc, "is_encrypted", False))
            sigs = self._document_has_digital_signatures(doc)
            form_fields=0; links=0; images=0; text_pages=0; scan_pages=0; odd_sizes=[]
            sizes={}
            for i in range(pages):
                p=doc[i]; r=p.rect
                key=(round(r.width,1), round(r.height,1)); sizes[key]=sizes.get(key,0)+1
                txt=(p.get_text("text") or "").strip()
                if len(txt)>=20: text_pages+=1
                else: scan_pages+=1
                try: images += len(p.get_images(full=True))
                except Exception: pass
                try: links += len(p.get_links())
                except Exception: pass
                try:
                    ws=p.widgets()
                    if ws:
                        form_fields += sum(1 for _ in ws)
                except Exception: pass
            if len(sizes)>1:
                warnings.append(f"Meerdere paginaformaten gevonden ({len(sizes)} formaten).")
            if scan_pages:
                warnings.append(f"{scan_pages} pagina('s) hebben weinig/geen selecteerbare tekst; OCR kan nodig zijn.")
            if sigs:
                warnings.append("Digitaal handtekeningveld gevonden; bewerken kan een bestaande handtekening ongeldig maken.")
            if encrypted:
                warnings.append("Document gebruikt PDF-beveiliging/encryptie; controleer rechten en opslag na bewerking.")
            if form_fields:
                warnings.append(f"Interactieve formuliervelden gevonden ({form_fields}); controleer deze na opslaan.")
            path=t.path if t.path and os.path.exists(t.path) else None
            size_mb=os.path.getsize(path)/(1024*1024) if path else 0
            if size_mb>100: warnings.append("Zeer groot PDF-bestand (>100 MB); bewerkingen kunnen extra tijd/geheugen vragen.")
            info=[
                f"Bestand: {os.path.basename(path) if path else 'Nog niet opgeslagen'}",
                f"Pagina's: {pages}", f"Grootte: {size_mb:.1f} MB",
                f"Pagina's met tekst: {text_pages}", f"Waarschijnlijke scanpagina's: {scan_pages}",
                f"Afbeeldingen: {images}", f"Links: {links}", f"Formuliervelden: {form_fields}",
                f"Digitale handtekeningvelden: {'ja' if sigs else 'nee'}",
                f"Encryptie/beveiliging gedetecteerd: {'ja' if encrypted else 'nee'}",
                f"Verschillende paginaformaten: {len(sizes)}",
            ]
            report=(f"ABEL PDF Pro {VERSION} - Professionele PDF-preflight\n" + "="*58 + "\n\n" + "\n".join(info) + "\n\n")
            if warnings:
                report += "AANDACHTSPUNTEN\n- " + "\n- ".join(warnings)
                verdict="CONTROLE AANBEVOLEN"
            else:
                report += "AANDACHTSPUNTEN\nGeen directe aandachtspunten gevonden."
                verdict="BASISCONTROLE OK"
            report += f"\n\nUITKOMST: {verdict}\n\nDeze preflight is een praktische technische controle en geen volledige ISO/PDF-A-, certificaat- of Adobe-compatibiliteitsgarantie."
            win=tk.Toplevel(self); win.title("ABEL PDF Pro - Professionele PDF-preflight"); win.geometry("780x590")
            box=tk.Text(win,wrap="word",font=("Segoe UI",10),padx=12,pady=12); box.pack(fill="both",expand=True); box.insert("1.0",report); box.configure(state="disabled")
            bar=ttk.Frame(win); bar.pack(fill="x",padx=10,pady=8)
            def save_report():
                out=filedialog.asksaveasfilename(title="Preflight-rapport opslaan",defaultextension=".txt",filetypes=[("Tekstbestand","*.txt")],initialfile="ABEL_PDF_preflight.txt")
                if out:
                    Path(out).write_text(report,encoding="utf-8"); self.status.set("Preflight-rapport opgeslagen.")
            ttk.Button(bar,text="Rapport opslaan...",command=save_report).pack(side="left")
            ttk.Button(bar,text="Sluiten",command=win.destroy).pack(side="right")
            win.lift(); win.focus_force()
        except Exception as e:
            messagebox.showerror("PDF-preflight", f"Preflight mislukt:\n{e}")

    def reliability_check(self):
        t = self.current()
        if not t:
            messagebox.showinfo("Betrouwbaarheidscontrole", "Open eerst een PDF.")
            return
        issues = []
        try:
            pages = len(t.doc)
            for i in range(pages):
                page = t.doc[i]
                _ = page.rect
                _ = page.get_text("text")
            if self._document_has_digital_signatures(t.doc):
                issues.append("Digitaal handtekeningveld gevonden: bewerken kan de handtekening ongeldig maken.")
            result = f"Pagina's gecontroleerd: {pages}\nBestandsstructuur: leesbaar\n"
            result += ("\nWaarschuwingen:\n- " + "\n- ".join(issues)) if issues else "\nGeen directe structurele problemen gevonden."
            result += "\n\nLet op: dit is een technische leesbaarheidscontrole, geen volledige PDF/A-, certificaat- of Adobe-compatibiliteitsgarantie."
            messagebox.showinfo("ABEL PDF Pro - Betrouwbaarheidscontrole", result)
        except Exception as e:
            messagebox.showerror("Betrouwbaarheidscontrole", f"Probleem gevonden bij het lezen van de PDF:\n\n{e}")

    def system_check(self):
        try:
            import struct
            arch = f"{struct.calcsize('P')*8}-bit"
            py = sys.version.split()[0]
            frozen = "Ja" if getattr(sys, "frozen", False) else "Nee"
            tess = self._tesseract_path() or "Niet gevonden"
            config_ok = os.path.isdir(CONFIG_DIR)
            lines=[
                f"ABEL PDF Pro: {VERSION}",
                f"Programma-architectuur: {arch}",
                f"Python-runtime: {py}",
                f"Gebundelde EXE: {frozen}",
                f"OCR/Tesseract: {tess}",
                f"Instellingenmap: {'OK' if config_ok else 'Niet gevonden'}",
                f"Logbestand: {LOG_FILE}",
            ]
            messagebox.showinfo("ABEL PDF Pro - Systeemcontrole", "\n".join(lines))
        except Exception as e:
            messagebox.showerror("Systeemcontrole", str(e))

    def _tab_context_menu(self, event):
        try:
            idx=self.nb.index(f"@{event.x},{event.y}")
            self.nb.select(idx)
        except Exception:
            return
        menu=tk.Menu(self, tearoff=0)
        menu.add_command(label="Opslaan", command=self.save)
        menu.add_command(label="Opslaan als...", command=self.save_as)
        menu.add_separator()
        menu.add_command(label="Sluiten", command=self.close_current_tab)
        menu.add_command(label="Alle documenten sluiten", command=self.close_all_tabs)
        try: menu.tk_popup(event.x_root, event.y_root)
        finally:
            try: menu.grab_release()
            except Exception: pass

    def _middle_close_tab(self, event):
        try:
            idx=self.nb.index(f"@{event.x},{event.y}")
            self.nb.select(idx)
            self.after_idle(self.close_current_tab)
        except Exception:
            pass

    def quick_search_document(self):
        term = self.quick_search.get().strip() if hasattr(self, "quick_search") else ""
        if not term:
            return self.search()
        t = self.current()
        if not t:
            messagebox.showinfo("Zoeken", "Open eerst een PDF-document.")
            return
        t._search_serial = getattr(t,"_search_serial",0)+1
        serial = t._search_serial; revision = t.revision
        t.search_term = term
        t.search_hits = []
        t.search_pos = -1
        self.status.set(f"Zoeken naar '{term}'...")
        pages = list(range(t.page_count))
        def step(offset=0):
            if t.doc.is_closed or t.search_term != term or t._search_serial != serial or t.revision != revision: return
            end = min(offset + 8, len(pages))
            try:
                for i in pages[offset:end]:
                    for rect in search_page(t.doc.load_page(i), term):
                        t.search_hits.append((i, rect))
            except Exception as e:
                self.status.set(f"Zoekfout: {e}")
                return
            if end < len(pages):
                self.after(1, lambda: step(end))
            else:
                if not t.search_hits:
                    self.status.set(f"Geen resultaten voor '{term}'.")
                    self.search_var.set("Geen resultaten; scan? Gebruik PDF doorzoekbaar maken")
                    return
                t.search_pos = 0
                self.search_var.set(f"1 / {len(t.search_hits)}")
                self.search_nav(0)
                self.status.set(f"{len(t.search_hits)} resultaat/resultaten voor '{term}'.")
        step()

    def search(self):
        t = self.current()
        if not t:
            return
        term = simpledialog.askstring("Zoeken", "Zoektekst:", initialvalue=t.search_term)
        if not term:
            return
        t._search_serial = getattr(t,"_search_serial",0)+1
        serial = t._search_serial; revision = t.revision
        t.search_term = term
        t.search_hits = []
        t.search_pos = -1
        self.status.set(f"Zoeken naar '{term}'...")
        self.search_var.set("Zoeken...")
        self.update_idletasks()

        def step(page_no=0):
            if t.doc.is_closed or t.search_term != term or t._search_serial != serial or t.revision != revision: return
            try:
                stop = min(t.page_count, page_no + 8)
                for i in range(page_no, stop):
                    for r in search_page(t.doc[i], term):
                        t.search_hits.append((i, r))
                self.search_var.set(f"Zoeken: {stop}/{t.page_count}")
                if stop < t.page_count:
                    self.after(1, lambda: step(stop))
                    return
                if not t.search_hits:
                    self.search_var.set("")
                    self.status.set(f"Geen resultaten voor '{term}'.")
                    messagebox.showinfo("Zoeken", "Geen resultaten gevonden.")
                    return
                t.search_pos = 0
                i, r = t.search_hits[0]
                t.page_index = i
                t._last_render_key = None
                t.render([r])
                self.refresh_status()
                self.status.set(f"{len(t.search_hits)} resultaat/resultaten voor '{term}'.")
            except Exception as e:
                self.search_var.set("")
                messagebox.showerror("Zoeken", str(e))
        self.after(1, step)

    def search_nav(self, delta):
        t = self.current()
        if not t or not t.search_hits: return
        t.search_pos = (t.search_pos + delta) % len(t.search_hits)
        i, r = t.search_hits[t.search_pos]; t.page_index = i; t._last_render_key = None; t.render([r]); self.refresh_status()

    def _replace_or_remove_existing_text(self, remove_only=False):
        """Veilige praktische PDF-tekstbewerking via redactie + nieuwe tekstlaag."""
        t = self.current()
        if not t:
            return
        title = "Bestaande tekst verwijderen" if remove_only else "Bestaande tekst vervangen"
        old = simpledialog.askstring(title, "Welke bestaande tekst wil je " + ("verwijderen?" if remove_only else "vervangen?"), parent=self)
        if not old:
            return
        new = ""
        if not remove_only:
            new = simpledialog.askstring(title, "Nieuwe tekst:", initialvalue=old, parent=self)
            if new is None:
                return
        scope = messagebox.askyesnocancel(title, "Alle pagina's verwerken?\n\nJa = hele document\nNee = alleen huidige pagina\nAnnuleren = stoppen", parent=self)
        if scope is None:
            return
        pages = range(t.page_count) if scope else [t.page_index]
        hits=[]
        try:
            for pno in pages:
                page=t.doc[pno]
                for rect in page.search_for(old):
                    hits.append((pno, fitz.Rect(rect)))
        except Exception as e:
            messagebox.showerror(title, f"Zoeken mislukt.\n\n{e}")
            return
        if not hits:
            messagebox.showinfo(title, "De opgegeven tekst is niet gevonden.")
            return
        action = "verwijderd" if remove_only else "vervangen"
        if not messagebox.askyesno(title, f"{len(hits)} tekstfragment(en) gevonden.\n\nDeze worden {action}. De wijziging kan met Ctrl+Z worden teruggedraaid.\n\nDoorgaan?", parent=self):
            return
        try:
            if not t.remember_before_edit():
                raise RuntimeError("Er kon geen veilige Undo-snapshot worden gemaakt.")
            by_page={}
            for pno, rect in hits:
                by_page.setdefault(pno, []).append(rect)
            for pno, rects in by_page.items():
                page=t.doc[pno]
                for rect in rects:
                    page.add_redact_annot(rect, fill=(1,1,1))
                page.apply_redactions()
                if not remove_only and new:
                    for rect in rects:
                        # Gebruik de oorspronkelijke teksthoogte als praktische basis voor lettergrootte.
                        fs=max(6.0, min(18.0, rect.height * 0.72))
                        box=fitz.Rect(rect.x0, rect.y0, max(rect.x1, rect.x0+20), rect.y1 + max(3, rect.height*0.35))
                        rc=page.insert_textbox(box, new, fontsize=fs, fontname="helv", color=(0,0,0), align=0)
                        if rc < 0:
                            # Iets ruimere box voor langere vervangende tekst.
                            box.x1=min(page.rect.x1-3, max(box.x1, box.x0 + max(80, len(new)*fs*0.55)))
                            page.insert_textbox(box, new, fontsize=max(6.0, fs*0.88), fontname="helv", color=(0,0,0), align=0)
            t.mark_modified(); t.render(); t.refresh_thumbnails(); self.refresh_status()
            self.status.set(f"{len(hits)} tekstfragment(en) {action}. Ctrl+Z maakt dit ongedaan.")
            messagebox.showinfo(title, f"Klaar: {len(hits)} tekstfragment(en) {action}.\n\nControleer de opmaak visueel voordat je opslaat. Ctrl+Z kan de hele bewerking terugdraaien.")
        except Exception as e:
            messagebox.showerror(title, f"Bewerken mislukt.\n\n{e}")

    def replace_existing_text(self, event=None):
        self._replace_or_remove_existing_text(False)
        return "break" if event else None

    def delete_mouse_selection(self, event=None):
        t = self.current()
        if event is not None and (not t or self.focus_get() is not t.canvas):
            return None
        return self.replace_mouse_selection(event, remove_only=True)

    def replace_mouse_selection(self, event=None, remove_only=False):
        t = self.current()
        if not t or not t.selected_text or not t.selection_rect:
            messagebox.showinfo("Tekst vervangen", "Sleep eerst met de muis over de tekst die je wilt wijzigen.")
            return "break" if event else None
        new = "" if remove_only else simpledialog.askstring("Geselecteerde tekst vervangen", "Nieuwe tekst (leeg = verwijderen):", initialvalue=t.selected_text, parent=self)
        if new is None:
            return "break" if event else None
        candidate = None
        try:
            candidate = fitz.open(stream=t.doc.tobytes(garbage=0, deflate=False, no_new_id=True), filetype="pdf")
            replace_selected_text(candidate, t.page_index, t.selection_rect, new)
            if not self._confirm_edit_preview(t.doc, candidate, t.page_index, t.selection_rect):
                return "break" if event else None
            if not t.remember_before_edit():
                raise RuntimeError("Er kon geen Undo-kopie worden gemaakt.")
            original = t.doc
            t.doc = candidate
            candidate = None
            original.close()
            t.clear_text_selection()
            t.mark_modified()
            t.render()
            t.refresh_thumbnails()
            self.refresh_status()
            action = "verwijderd" if not new.strip() else "vervangen"
            self.status.set(f"Geselecteerde tekst {action}. Controleer de opmaak en sla de PDF op; Ctrl+Z maakt dit ongedaan.")
        except Exception as exc:
            messagebox.showerror("Tekst vervangen", str(exc), parent=self)
        finally:
            if candidate is not None:
                candidate.close()
        return "break" if event else None

    def _confirm_edit_preview(self, before, after, page_no, rect):
        area = fitz.Rect(rect)
        page=before[page_no]
        area = fitz.Rect(area.x0-25, area.y0-20, area.x1+100, area.y1+25) & (page.rect*page.derotation_matrix)
        win = tk.Toplevel(self)
        win.title("Controleer tekst vóór toepassen")
        win.transient(self)
        win.grab_set()
        images = []
        for label, doc in (("Voor", before), ("Na", after)):
            page=doc[page_no]
            pix = page.get_pixmap(matrix=fitz.Matrix(2,2), clip=area*page.rotation_matrix, alpha=False)
            thumb = Image.frombytes("RGB", (pix.width,pix.height), pix.samples)
            thumb.thumbnail((550,330))
            photo = ImageTk.PhotoImage(thumb)
            images.append(photo)
            col = ttk.Frame(win, padding=12)
            col.pack(side="left", fill="both", expand=True)
            ttk.Label(col, text=label, font=("Segoe UI",11,"bold")).pack(anchor="w")
            ttk.Label(col, image=photo).pack()
        result = {"apply": False}
        buttons = ttk.Frame(win, padding=12)
        buttons.pack(side="bottom", fill="x")
        def close(apply=False):
            result["apply"] = apply
            win.destroy()
        ttk.Button(buttons, text="Annuleren", command=close).pack(side="right")
        ttk.Button(buttons, text="Wijziging toepassen", command=lambda: close(True)).pack(side="right", padx=8)
        win.protocol("WM_DELETE_WINDOW", close)
        self.wait_window(win)
        return result["apply"]

    def redact_mouse_selection(self):
        t = self.current()
        if not t or not t.selection_rect:
            messagebox.showinfo("Vertrouwelijke gegevens verwijderen", "Sleep met de muis over het hele gebied dat je wilt verwijderen.")
            return
        if not messagebox.askyesno("Definitief verwijderen", "Alle inhoud onder de geselecteerde rechthoek wordt uit een NIEUWE PDF verwijderd en zwart gemaakt. Controleer of de selectie volledig is. Doorgaan?", icon="warning", parent=self):
            return
        candidate = None
        try:
            candidate = fitz.open(stream=t.doc.tobytes(garbage=0, deflate=False, no_new_id=True), filetype="pdf")
            redact_area(candidate, t.page_index, t.selection_rect)
            selected_text = t.selected_text
            output = save_verified_version(candidate, t.path, verifier=lambda path: verify_redaction_file(path, t.page_index, t.selection_rect, selected_text))
            evidence = verify_redaction_file(output, t.page_index, t.selection_rect, selected_text)
            report = str(output) + ".controle.txt"
            with open(report, "w", encoding="utf-8") as file:
                file.write(f"ABEL PDF Pro {VERSION} - verwijdercontrole\nBestand: {output.name}\nPagina: {evidence['page']}\nTekst in selectie: {'JA' if evidence['text_remaining'] else 'NEE'}\nZwarte pixels: {'JA' if evidence['black_area'] else 'NEE'}\nSHA-256: {evidence['sha256']}\n\nVisuele controle van de hele pagina blijft nodig.\n")
            messagebox.showinfo("Vertrouwelijke gegevens verwijderd", f"Nieuwe PDF gecontroleerd en opgeslagen:\n{output}\n\nRapport: {report}\nControleer de hele pagina visueel vóór delen.", parent=self)
            self.status.set(f"Verwijderde versie: {output}")
        except Exception as exc:
            messagebox.showerror("Definitief verwijderen", str(exc), parent=self)
        finally:
            if candidate is not None:
                candidate.close()

    def redact_search_everywhere(self):
        tab = self.current()
        if not tab:
            return
        entry = simpledialog.askstring("Vertrouwelijke tekst verwijderen",
                                     "Welke tekst wil je in de hele PDF zwartmaken?\nMeerdere termen: scheid ze met een puntkomma (;). Maximaal 20.",
                                     parent=self)
        if entry is None:
            return
        try:
            terms = list(dict((text.strip().casefold(), text.strip()) for text in entry.split(";") if text.strip()).values())
            if not 1 <= len(terms) <= 20:
                raise ValueError("Vul één tot twintig termen in, gescheiden met puntkomma's.")
            found = [count_text_matches(tab.doc, text) for text in terms]
            missing = [str(i) for i, counts in enumerate(found, 1) if not counts]
            if missing:
                raise ValueError("Geen selecteerbare tekst voor zoekterm(en) " + ", ".join(missing) + ". Controleer spelling of voer OCR uit.")
            pages = sorted({page for counts in found for page in counts})
            per_term = ", ".join(f"{i}: {sum(counts.values())}" for i, counts in enumerate(found, 1))
            scans = [i + 1 for i, page in enumerate(tab.doc) if not page.get_text().strip()]
            message = (f"{len(terms)} term(en); treffers per term: {per_term}.\n"
                       f"Pagina's met treffers: {', '.join(map(str, pages))}.\n"
                       f"Ingesloten bestanden: {tab.doc.embfile_count()}.\n"
                       f"Pagina's zonder selecteerbare tekst: {len(scans)}.\n\n"
                       "Er wordt een NIEUWE PDF gemaakt. Metadata, bijlagen, links, opmerkingen en actieve inhoud worden verwijderd; "
                       "formuliervelden kunnen veranderen en bestaande digitale handtekeningen worden ongeldig. "
                       "Scanpagina's zonder tekstlaag blokkeren de export. Controleer alle pagina's daarna visueel. Doorgaan?")
            if not messagebox.askyesno("Controle vóór verwijderen", message, icon="warning", parent=self):
                return
            output, report = create_private_copy(tab.doc, tab.path, terms)
            report_path = Path(str(output) + ".controle.txt")
            report_path.write_text(
                f"ABEL PDF Pro {VERSION} - vertrouwelijke kopie\n"
                f"PDF: {output.name}\nTreffers: {report['hits']}\nTermen: {len(terms)}\n"
                f"Treffers per term: {report['term_counts']}\nPagina's: {report['pages']}\n"
                f"Ingesloten bestanden verwijderd: {report['attachments_removed']}\n"
                f"Pagina's zonder tekst, visueel controleren: {report['pages_without_text']}\n"
                f"SHA-256: {report['sha256']}\n\n"
                "Zoekterm is alleen in selecteerbare tekst gecontroleerd. Controleer scans, pagina's, verborgen inhoud en uiterlijk zelf.\n",
                encoding="utf-8")
            self.status.set(f"Vertrouwelijke kopie: {output}")
            messagebox.showinfo("Nieuwe PDF gemaakt", f"Nieuwe PDF: {output}\nControleverslag: {report_path}\n\nControleer alles vóór delen.", parent=self)
        except Exception as exc:
            messagebox.showerror("Vertrouwelijke tekst verwijderen", str(exc), parent=self)

    def remove_existing_text(self):
        self._replace_or_remove_existing_text(True)

    def _mark_text(self, underline=False):
        t = self.current()
        if not t: return
        term = simpledialog.askstring("Onderstrepen" if underline else "Markeren", "Welke tekst op de huidige pagina?")
        if not term: return
        page = t.doc[t.page_index]
        rects = page.search_for(term)
        if not rects:
            messagebox.showinfo("Annotatie", "Deze tekst staat niet op de huidige pagina."); return
        try:
            if not t.remember_before_edit():return
            for r in rects:
                annot = page.add_underline_annot(r) if underline else page.add_highlight_annot(r)
                annot.update(); t.undo_stack.append((t.page_index, annot.xref))
            t.mark_modified(); t.render(); t.refresh_thumbnails()
            self.status.set(f"{len(rects)} markering(en) toegevoegd. Gebruik Opslaan als om te bewaren.")
        except Exception as e:
            messagebox.showerror("Annotatie", str(e))

    def highlight_text(self): self._mark_text(False)
    def underline_text(self): self._mark_text(True)

    def add_note(self):
        t = self.current()
        if not t: return
        text = simpledialog.askstring("Notitie", "Tekst van de notitie:")
        if text: t.begin_click_action("note", text)

    def add_textbox(self):
        t = self.current()
        if not t: return
        text = simpledialog.askstring("Tekstvak", "Tekst:")
        if text: t.begin_click_action("text", text)

    def stop_active_tool(self):
        t = self.current()
        if t:
            t.stop_tools()
        self.status.set("Actief gereedschap gestopt.")

    def free_draw(self):
        t = self.current()
        if t:
            t.begin_ink()

    def _choose_image_payload(self, title, default_width):
        p = filedialog.askopenfilename(
            title=title,
            filetypes=[("Afbeeldingen", "*.png;*.jpg;*.jpeg;*.bmp"), ("PNG", "*.png"), ("JPEG", "*.jpg;*.jpeg")]
        )
        if not p:
            return None
        try:
            with Image.open(p) as im:
                iw, ih = im.size
            width = float(default_width)
            height = max(20.0, width * ih / max(1, iw))
            return (p, width, height)
        except Exception as e:
            messagebox.showerror(title, f"Afbeelding kan niet worden gelezen.\n\n{e}")
            return None

    def insert_image(self):
        t = self.current()
        if not t:
            return
        payload = self._choose_image_payload("Afbeelding plaatsen", 180)
        if payload:
            t.begin_click_action("image", payload)
            self.status.set("Klik op de plek waar de afbeelding moet komen.")

    def insert_signature_image(self):
        t = self.current()
        if not t:
            return
        payload = self._choose_image_payload("Handtekening-afbeelding kiezen", 140)
        if payload:
            t.begin_click_action("signature", payload)
            self.status.set("Klik op de plek voor de visuele handtekening. Dit is geen certificaat-handtekening.")

    def edit_form_fields(self):
        return open_forms(self)
        t = self.current()
        if not t:
            return
        fields = []
        try:
            for pno in range(t.page_count):
                page = t.doc[pno]
                widgets = list(page.widgets() or [])
                for w in widgets:
                    fields.append((pno, w.xref, w.field_name or f"Veld {w.xref}",
                                   w.field_type_string or "Onbekend", str(w.field_value or "")))
        except Exception as e:
            messagebox.showerror("Formulieren", str(e))
            return
        if not fields:
            messagebox.showinfo("Formulieren", "In deze PDF zijn geen ondersteunde AcroForm-velden gevonden.")
            return

        win = tk.Toplevel(self)
        win.title("PDF-formuliervelden")
        win.geometry("760x500")
        win.transient(self)

        tree = ttk.Treeview(win, columns=("page","name","type","value"), show="headings")
        for col, txt, width in [("page","Pagina",70),("name","Naam",220),("type","Type",120),("value","Waarde",280)]:
            tree.heading(col, text=txt)
            tree.column(col, width=width, anchor="w")
        tree.pack(fill="both", expand=True, padx=8, pady=8)

        index_map = {}
        for idx, (pno, xref, name, typ, value) in enumerate(fields):
            iid = tree.insert("", "end", values=(pno+1, name, typ, value))
            index_map[iid] = (pno, xref)

        def edit_selected():
            sel = tree.selection()
            if not sel:
                return
            iid = sel[0]
            pno, xref = index_map[iid]
            page = t.doc[pno]
            widget = None
            for w in list(page.widgets() or []):
                if w.xref == xref:
                    widget = w
                    break
            if widget is None:
                messagebox.showerror("Formulieren", "Het veld kon niet opnieuw worden gevonden.")
                return
            current = str(widget.field_value or "")
            value = simpledialog.askstring("Formulierveld", f"{widget.field_name or 'Veld'}:", initialvalue=current, parent=win)
            if value is None:
                return
            try:
                widget.field_value = value
                widget.update()
                t.mark_modified()
                vals = list(tree.item(iid, "values"))
                vals[3] = value
                tree.item(iid, values=vals)
                t.page_index = pno
                t.render()
                self.refresh_status()
                self.status.set("Formulierveld bijgewerkt. Gebruik Opslaan als om te bewaren.")
            except Exception as e:
                messagebox.showerror("Formulieren", str(e))

        tree.bind("<Double-1>", lambda e: edit_selected())
        btns = ttk.Frame(win, padding=8)
        btns.pack(fill="x")
        ttk.Button(btns, text="Geselecteerd veld invullen", command=edit_selected).pack(side="left")
        ttk.Button(btns, text="Sluiten", command=win.destroy).pack(side="right")

    def create_pdf_from_images(self):
        paths = filedialog.askopenfilenames(
            title="Afbeeldingen kiezen",
            filetypes=[("Afbeeldingen", "*.png;*.jpg;*.jpeg;*.bmp"), ("PNG", "*.png"), ("JPEG", "*.jpg;*.jpeg")]
        )
        if not paths:
            return
        out = filedialog.asksaveasfilename(
            defaultextension=".pdf",
            initialfile="afbeeldingen.pdf",
            filetypes=[("PDF", "*.pdf")]
        )
        if not out:
            return
        try:
            doc = fitz.open()
            for p in paths:
                with Image.open(p) as im:
                    iw, ih = im.size
                # A4-ish page, portrait/landscape based on image
                if iw >= ih:
                    pw, ph = 841.89, 595.48
                else:
                    pw, ph = 595.48, 841.89
                page = doc.new_page(width=pw, height=ph)
                margin = 24
                rect = fitz.Rect(margin, margin, pw-margin, ph-margin)
                page.insert_image(rect, filename=p, keep_proportion=True)
            doc.save(out, deflate=True, garbage=4)
            doc.close()
            messagebox.showinfo("PDF maken", f"PDF gemaakt met {len(paths)} afbeelding(en).")
            self.status.set(f"Nieuwe PDF gemaakt: {out}")
        except Exception as e:
            messagebox.showerror("PDF maken", str(e))


    def _signature_sidecar(self, pdf_path):
        return pdf_path + ".abelsig.json"

    def create_test_certificate_bundle(self):
        folder = filedialog.askdirectory(title="Kies map voor testcertificaat")
        if not folder:
            return
        try:
            import json, secrets
            cert_id = secrets.token_hex(16)
            private_key = secrets.token_bytes(32)
            public_tag = hashlib.sha256(private_key).hexdigest()
            bundle = {
                "format": "ABEL-PDF-TEST-CERT-1",
                "certificate_id": cert_id,
                "display_name": "ABEL PDF Pro Testcertificaat",
                "created_utc": datetime.now(timezone.utc).isoformat(),
                "public_tag": public_tag,
                "private_key_b64": base64.b64encode(private_key).decode("ascii"),
                "warning": "Alleen lokaal testgebruik; niet publiek vertrouwd of gekwalificeerd."
            }
            out = os.path.join(folder, "ABEL_PDF_Testcertificaat.json")
            with open(out, "w", encoding="utf-8") as f:
                json.dump(bundle, f, indent=2, ensure_ascii=False)
            messagebox.showinfo("Testcertificaat",
                                "Testcertificaat gemaakt.\n\n"
                                "Dit is uitsluitend voor lokaal testgebruik en is GEEN "
                                "officiële PAdES/eIDAS-gekwalificeerde handtekening.")
            self.status.set(f"Testcertificaat gemaakt: {out}")
        except Exception as e:
            messagebox.showerror("Testcertificaat", str(e))

    def digital_sign_pdf(self):
        t = self.current()
        if not t:
            messagebox.showinfo("Digitaal ondertekenen", "Open eerst een PDF.")
            return
        cert = filedialog.askopenfilename(
            title="Kies ABEL testsleutel voor lokale integriteitscontrole",
            filetypes=[("ABEL testcertificaat", "*.json"), ("JSON", "*.json")]
        )
        if not cert:
            return
        out = filedialog.asksaveasfilename(
            title="PDF met lokale integriteitscontrole opslaan als",
            defaultextension=".pdf",
            initialfile=os.path.splitext(os.path.basename(t.path))[0] + "_ondertekend.pdf",
            filetypes=[("PDF", "*.pdf")]
        )
        if not out:
            return
        try:
            import json, hmac
            with open(cert, "r", encoding="utf-8") as f:
                bundle = json.load(f)
            if bundle.get("format") != "ABEL-PDF-TEST-CERT-1":
                raise ValueError("Dit certificaatformaat wordt niet ondersteund.")
            key = base64.b64decode(bundle["private_key_b64"])

            tmp = out + ".tmp"
            d = fitz.open()
            d.insert_pdf(t.doc)
            meta = d.metadata or {}
            meta["producer"] = f"{APP_NAME} {VERSION}"
            meta["subject"] = ((meta.get("subject") or "") + " | ABEL lokaal cryptografisch ondertekend").strip(" |")
            d.set_metadata(meta)
            d.save(tmp, garbage=4, deflate=True)
            d.close()

            with open(tmp, "rb") as f:
                pdf_bytes = f.read()
            digest = hashlib.sha256(pdf_bytes).hexdigest()
            signature = hmac.new(key, pdf_bytes, hashlib.sha256).hexdigest()

            record = {
                "format": "ABEL-PDF-LOCAL-SIGNATURE-1",
                "algorithm": "HMAC-SHA256",
                "pdf_filename": os.path.basename(out),
                "signed_utc": datetime.now(timezone.utc).isoformat(),
                "certificate_id": bundle.get("certificate_id"),
                "display_name": bundle.get("display_name"),
                "public_tag": bundle.get("public_tag"),
                "sha256": digest,
                "signature_hmac_sha256": signature,
                "verification_note":
                    "Lokale integriteitscontrole van ABEL PDF Pro; geen officiële PAdES/eIDAS-status."
            }
            os.replace(tmp, out)
            with open(self._signature_sidecar(out), "w", encoding="utf-8") as f:
                json.dump(record, f, indent=2, ensure_ascii=False)

            messagebox.showinfo(
                "Lokale integriteitscontrole",
                "Een aparte ABEL-controlefile is gemaakt.\n\n"
                "Dit is GEEN ingebedde PDF-handtekening en geen officiële PAdES/eIDAS-handtekening."
            )
            self.status.set(f"Lokale integriteitscontrole gemaakt: {out}")
        except Exception as e:
            try:
                if os.path.exists(out + ".tmp"):
                    os.remove(out + ".tmp")
            except:
                pass
            messagebox.showerror("Lokale integriteitscontrole", str(e))

    def verify_signed_pdf(self):
        pdf_path = filedialog.askopenfilename(
            title="PDF met ABEL-controlefile controleren",
            filetypes=[("PDF", "*.pdf")]
        )
        if not pdf_path:
            return
        sig_path = self._signature_sidecar(pdf_path)
        if not os.path.exists(sig_path):
            messagebox.showwarning(
                "Ondertekening controleren",
                "Bij deze PDF is geen ABEL-ondertekeningsbestand gevonden."
            )
            return
        cert = filedialog.askopenfilename(
            title="Kies hetzelfde ABEL testcertificaat",
            filetypes=[("ABEL testcertificaat", "*.json"), ("JSON", "*.json")]
        )
        if not cert:
            return
        try:
            import json, hmac
            with open(sig_path, "r", encoding="utf-8") as f:
                rec = json.load(f)
            with open(cert, "r", encoding="utf-8") as f:
                bundle = json.load(f)
            key = base64.b64decode(bundle["private_key_b64"])
            with open(pdf_path, "rb") as f:
                data = f.read()
            digest = hashlib.sha256(data).hexdigest()
            expected = hmac.new(key, data, hashlib.sha256).hexdigest()

            id_ok = rec.get("certificate_id") == bundle.get("certificate_id")
            hash_ok = rec.get("sha256") == digest
            sig_ok = hmac.compare_digest(rec.get("signature_hmac_sha256",""), expected)

            if id_ok and hash_ok and sig_ok:
                messagebox.showinfo(
                    "Ondertekening controleren",
                    "CONTROLE GESLAAGD\n\n"
                    "De PDF is sinds de lokale ABEL-ondertekening niet gewijzigd.\n\n"
                    "Dit is een lokale integriteitscontrole, geen ingebedde PDF-handtekening."
                )
                self.status.set("Lokale digitale ondertekening: geldig")
            else:
                messagebox.showerror(
                    "Ondertekening controleren",
                    "CONTROLE MISLUKT\n\n"
                    "De PDF, het certificaat of het ondertekeningsbestand komt niet overeen."
                )
                self.status.set("Lokale digitale ondertekening: ONGELDIG")
        except Exception as e:
            messagebox.showerror("Ondertekening controleren", str(e))

    def undo_edit(self):
        t = self.current()
        if t and t.undo_edit():
            self.refresh_status(); self.status.set("Wijziging ongedaan gemaakt. Ctrl+Y zet hem terug.")
        elif t: self.status.set("Geen wijziging om ongedaan te maken.")

    def redo_edit(self):
        t = self.current()
        if t and t.redo_edit():
            self.refresh_status(); self.status.set("Wijziging opnieuw uitgevoerd.")
        elif t: self.status.set("Geen wijziging om opnieuw uit te voeren.")

    def undo_annotation(self):
        self.undo_edit()

    def rotate_page(self):
        t = self.current()
        if not t: return
        try:
            if not t.remember_before_edit():return
            p = t.doc[t.page_index]; p.set_rotation((p.rotation + 90) % 360); t.mark_modified()
            t.render(); t.refresh_thumbnails(); self.status.set("Pagina gedraaid. Gebruik Opslaan als om te bewaren.")
        except Exception as e: messagebox.showerror("Draaien", str(e))

    def delete_page(self):
        t = self.current()
        if not t: return
        if t.page_count <= 1:
            messagebox.showwarning("Pagina verwijderen", "Een PDF moet minimaal één pagina behouden."); return
        if not messagebox.askyesno("Pagina verwijderen", f"Pagina {t.page_index+1} echt verwijderen?"): return
        try:
            if not t.remember_before_edit():return
            t.doc.delete_page(t.page_index); t.mark_modified(); t.page_index = min(t.page_index, t.page_count - 1)
            t.refresh_thumbnails(); t.render(); self.refresh_status(); self.status.set("Pagina verwijderd.")
        except Exception as e: messagebox.showerror("Pagina verwijderen", str(e))

    def move_page(self, delta):
        t = self.current()
        if not t: return
        old = t.page_index; new = old + delta
        if new < 0 or new >= t.page_count: return
        try:
            if not t.remember_before_edit():return
            order = list(range(t.page_count)); item = order.pop(old); order.insert(new, item)
            t.doc.select(order); t.page_index = new; t.mark_modified()
            t.refresh_thumbnails(); t.render(); self.refresh_status(); self.status.set("Pagina verplaatst.")
        except Exception as e: messagebox.showerror("Pagina verplaatsen", str(e))

    def insert_blank_page(self):
        t = self.current()
        if not t: return
        try:
            if not t.remember_before_edit():return
            rect = t.doc[t.page_index].rect
            t.doc.new_page(pno=t.page_index+1, width=rect.width, height=rect.height)
            t.page_index += 1; t.mark_modified(); t.refresh_thumbnails(); t.render(); self.refresh_status()
            self.status.set("Lege pagina ingevoegd.")
        except Exception as e: messagebox.showerror("Pagina invoegen", str(e))

    def insert_pdf_pages(self):
        t = self.current()
        if not t: return
        p = filedialog.askopenfilename(title="PDF invoegen", filetypes=[("PDF-bestanden", "*.pdf")])
        if not p: return
        try:
            if not t.remember_before_edit():return
            src = fitz.open(p); count = len(src); t.doc.insert_pdf(src, start_at=t.page_index+1); src.close()
            t.mark_modified(); t.refresh_thumbnails(); t.render(); self.refresh_status(); self.status.set(f"{count} pagina('s) ingevoegd.")
        except Exception as e: messagebox.showerror("PDF invoegen", str(e))

    def _document_has_digital_signatures(self, doc):
        """Best-effort detectie van bestaande PDF-handtekeningvelden."""
        try:
            if hasattr(doc, "get_sigflags") and int(doc.get_sigflags() or 0) > 0:
                return True
        except Exception:
            pass
        try:
            for page in doc:
                widgets = page.widgets()
                if widgets:
                    for w in widgets:
                        # PDF widget type 6 is doorgaans een signature field in MuPDF.
                        if getattr(w, "field_type", None) == 6 or "signature" in str(getattr(w, "field_type_string", "")).lower():
                            return True
        except Exception:
            pass
        return False

    def _confirm_signed_document_save(self, t):
        if not self._document_has_digital_signatures(t.doc):
            return True
        return messagebox.askyesno(
            "Digitaal ondertekende PDF",
            "ABEL heeft een digitaal handtekeningveld in deze PDF gevonden.\n\n"
            "Het wijzigen en opnieuw opslaan van een digitaal ondertekende PDF kan bestaande "
            "handtekeningen ongeldig maken.\n\nWil je toch doorgaan?",
            icon="warning", parent=self)

    def _write_current_document(self, t, out):
        tmp = out + ".abeltmp.pdf"
        if os.path.exists(tmp):
            os.remove(tmp)
        password = getattr(t, "password", None)
        full_save.write(t.doc, tmp, password)

        # v3.6: controleer de nieuw geschreven PDF vóórdat het origineel wordt vervangen.
        try:
            verify = full_save.reopen(tmp, password)
            if len(verify) != len(t.doc):
                verify.close()
                raise RuntimeError("Veilig opslaan afgebroken: paginatelling van de nieuwe PDF klopt niet.")
            # v4.2: structurele controle van ALLE pagina's. Dit leest pagina-objecten en tekstlaag
            # zodat beschadigingen eerder worden ontdekt dan met alleen eerste/laatste pagina.
            for page_no in range(len(verify)):
                page = verify[page_no]
                _ = page.rect
                try:
                    _ = page.get_text("text")
                except Exception as page_error:
                    verify.close()
                    raise RuntimeError(f"pagina {page_no + 1} kon niet volledig worden gelezen: {page_error}")
            verify.close()
        except Exception as e:
            try:
                if os.path.exists(tmp): os.remove(tmp)
            except Exception:
                pass
            raise RuntimeError(f"Veilig opslaan afgebroken: de nieuwe PDF kon niet worden gecontroleerd. {e}")

        same_source = os.path.abspath(out) == os.path.abspath(t.path)
        backup = None
        if same_source:
            # Bewaar vóór vervanging automatisch één laatste goede veiligheidskopie.
            try:
                if os.path.isfile(out):
                    backup = self._automatic_backup_path(out)
                    shutil.copy2(out, backup)
            except Exception:
                backup = None
            # Windows houdt geopende PDF-bestanden vaak vast; sluit daarom kort voor de vervanging.
            page_index = t.page_index
            try:
                t.doc.close()
            except Exception:
                pass
            try:
                os.replace(tmp, out)
                t.doc = full_save.reopen(out, password)
                t.page_index = min(page_index, max(0, len(t.doc)-1))
                t.undo_stack.clear()
                t._last_render_key = None
                t.refresh_thumbnails()
                t.render()
            except Exception:
                # Probeer bij een mislukte vervanging eerst de vorige versie terug te zetten.
                try:
                    if backup and os.path.exists(backup) and not os.path.exists(out):
                        shutil.copy2(backup, out)
                except Exception:
                    pass
                if getattr(t, "doc", None) is None or getattr(t.doc, "is_closed", False):
                    try:
                        t.doc = full_save.reopen(out, password)
                    except Exception:
                        pass
                raise
        else:
            os.replace(tmp, out)

    def save(self, tab=None):
        t = tab or self.current()
        if t and getattr(t, "modified", False) and not self._confirm_signed_document_save(t):
            self.status.set("Opslaan geannuleerd: digitaal ondertekend document niet gewijzigd.")
            return
        if not t:
            return False
        try:
            # Herstelbestanden en tijdelijke bronbestanden nooit stil overschrijven.
            src = os.path.abspath(t.path)
            in_recovery = os.path.abspath(RECOVERY_DIR) in src
            if in_recovery or not os.path.isfile(t.path):
                return bool(self.save_as(tab=t))
            self._write_current_document(t, t.path)
            t.mark_saved()
            t.clear_recovery()
            self.add_recent(t.path)
            self.status.set(f"Veilig opgeslagen en gecontroleerd: {os.path.basename(t.path)}")
            return True
        except Exception as e:
            messagebox.showerror("Opslaan", str(e))
            return False

    def save_new_verified_version(self):
        t = self.current()
        if not t:
            return
        try:
            output = save_verified_version(t.doc, t.path)
            self.status.set(f"Nieuwe gecontroleerde versie: {output}")
            messagebox.showinfo("Nieuwe versie opgeslagen", f"Het origineel is behouden.\n\nNieuwe PDF:\n{output}", parent=self)
        except Exception as exc:
            messagebox.showerror("Veilig opslaan", str(exc), parent=self)

    def export_pdfa_validated(self):
        t = self.current()
        if not t:
            return
        discovered = discover_pdfa_tools()
        remembered = self.settings.get("pdfa_paths", {})
        gs = remembered.get("ghostscript") if os.path.isfile(remembered.get("ghostscript", "")) else discovered["ghostscript"]
        validator = remembered.get("verapdf") if os.path.isfile(remembered.get("verapdf", "")) else discovered["verapdf"]
        if not gs:
            gs = filedialog.askopenfilename(title="Kies Ghostscript gswin64c.exe", filetypes=[("Programma", "*.exe"), ("Alle bestanden", "*.*")])
        if not gs:
            return
        if not validator:
            validator = filedialog.askopenfilename(title="Kies veraPDF verapdf.bat", filetypes=[("Batch", "*.bat"), ("Alle bestanden", "*.*")])
        if not validator:
            return
        profile = remembered.get("icc_profile") if os.path.isfile(remembered.get("icc_profile", "")) else discovered["icc_profile"]
        if not os.path.isfile(profile):
            profile = filedialog.askopenfilename(title="Kies een geldig sRGB ICC-profiel", filetypes=[("ICC/ICM", "*.icc *.icm"), ("Alle bestanden", "*.*")])
        if not profile:
            return
        self.settings["pdfa_paths"] = {"ghostscript": gs, "verapdf": validator, "icc_profile": profile}
        save_settings(self.settings)
        out = filedialog.asksaveasfilename(title="PDF/A-2b opslaan", defaultextension=".pdf", initialfile=Path(t.path).stem+"_PDF-A-2b.pdf", filetypes=[("PDF", "*.pdf")])
        if not out:
            return
        if os.path.exists(out):
            messagebox.showerror("PDF/A", "Kies een nieuwe bestandsnaam; een bestaand archiefbestand wordt niet overschreven.")
            return
        snapshot = t.doc.tobytes(garbage=0, deflate=False, no_new_id=True)
        def worker(progress, cancel):
            import tempfile
            progress(0, "PDF/A maken en met veraPDF controleren...")
            with tempfile.TemporaryDirectory(prefix="abel-pdfa-bron-") as folder:
                source = os.path.join(folder, "source.pdf")
                with open(source, "wb") as f:
                    f.write(snapshot)
                result = create_validated_pdfa(source, out, gs, validator, profile)
            progress(1, "PDF/A-2b validatie geslaagd")
            return result
        def done(path):
            messagebox.showinfo("PDF/A-2b", f"Archiefbestand is door veraPDF gevalideerd:\n{path}\n\nControleer het uiterlijk vóór archivering.", parent=self)
        self._run_background_job("PDF/A-2b export", 1, worker, done)

    def office_prerequisites(self):
        tools = discover_pdfa_tools()
        remembered = self.settings.get("pdfa_paths", {})
        for key in tools:
            chosen = remembered.get(key, "")
            if chosen and os.path.isfile(chosen):
                tools[key] = chosen
        ocr = self._tesseract_path()
        lines = ["OCR: " + ("gevonden: " + ocr if ocr else "ontbreekt"),
                 "OCR-talen: " + (", ".join(sorted(self._available_ocr_languages())) if ocr else "niet beschikbaar")]
        labels = {"ghostscript": "Ghostscript", "verapdf": "veraPDF", "icc_profile": "sRGB-profiel"}
        for key, label in labels.items():
            lines.append(label + ": " + (tools[key] or "ontbreekt; kies het bestand bij PDF/A-export"))
        lines += ["", "PDF/A wordt alleen opgeslagen na geslaagde veraPDF-controle.",
                  "Controleer OCR-tekst en de opmaak van de uitvoer zelf."]
        messagebox.showinfo("Kantoorcontrole", "\n".join(lines), parent=self)

    def save_as(self, tab=None):
        t = tab or self.current()
        if not t:
            return False
        out = filedialog.asksaveasfilename(defaultextension=".pdf", filetypes=[("PDF", "*.pdf")], initialfile=os.path.basename(t.path))
        if not out:
            return False
        old_recovery = t.recovery_path()
        try:
            self._write_current_document(t, out)
            # Het document blijft geopend onder de nieuwe naam.
            t.path = out
            t.mark_saved()
            if old_recovery:
                for rp in (old_recovery, old_recovery + ".json", old_recovery + ".tmp", old_recovery + ".json.tmp"):
                    try:
                        if os.path.exists(rp):
                            os.remove(rp)
                    except Exception:
                        pass
            t.clear_recovery()
            self.add_recent(out)
            self.update_tab_title(t)
            self.status.set(f"Opgeslagen als: {out}")
            return True
        except Exception as e:
            messagebox.showerror("Opslaan als", str(e))
            return False

    def save_encrypted(self):
        t = self.current()
        if not t: return
        pw = simpledialog.askstring("PDF beveiligen", "Wachtwoord voor openen:", show="*")
        if not pw: return
        out = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile="beveiligd_"+os.path.basename(t.path), filetypes=[("PDF", "*.pdf")])
        if not out: return
        try:
            full_save.write(t.doc, out, pw)
            messagebox.showinfo("PDF beveiligen", "Beveiligde PDF is opgeslagen.")
        except Exception as e: messagebox.showerror("PDF beveiligen", str(e))

    def export_page(self):
        t = self.current()
        if not t: return
        out = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile=f"pagina_{t.page_index+1}.pdf", filetypes=[("PDF", "*.pdf")])
        if not out: return
        try:
            d = fitz.open(); d.insert_pdf(t.doc, from_page=t.page_index, to_page=t.page_index); d.save(out); d.close(); self.status.set("Pagina geëxporteerd.")
        except Exception as e: messagebox.showerror("Exporteren", str(e))

    def merge_pdfs(self):
        paths = filedialog.askopenfilenames(title="Kies PDF-bestanden", filetypes=[("PDF", "*.pdf")])
        if len(paths) < 2: return
        out = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile="samengevoegd.pdf", filetypes=[("PDF", "*.pdf")])
        if not out: return
        try:
            d = fitz.open()
            for p in paths:
                s = fitz.open(p); d.insert_pdf(s); s.close()
            d.save(out, garbage=4, deflate=True); d.close(); messagebox.showinfo(APP_NAME, "PDF-bestanden zijn samengevoegd.")
        except Exception as e: messagebox.showerror("Samenvoegen", str(e))

    def split_pdf(self):
        t = self.current()
        if not t: return
        mode = simpledialog.askstring("PDF splitsen", "Bereik, bijvoorbeeld 1-3,5,8-10.\nLaat leeg voor iedere pagina apart:")
        folder = filedialog.askdirectory(title="Map voor uitvoer")
        if not folder: return
        try:
            stem = os.path.splitext(os.path.basename(t.path))[0]
            if not mode:
                groups = [[i] for i in range(t.page_count)]
            else:
                pages=[]
                for part in mode.split(','):
                    part=part.strip()
                    if '-' in part:
                        a,b=[int(x) for x in part.split('-',1)]; pages.extend(range(a-1,b))
                    else: pages.append(int(part)-1)
                pages=[p for p in pages if 0<=p<t.page_count]
                if not pages:
                    messagebox.showwarning("PDF splitsen", "Het opgegeven bereik bevat geen geldige pagina's.")
                    return
                groups=[pages]
            for gi, group in enumerate(groups,1):
                d=fitz.open()
                for pno in group: d.insert_pdf(t.doc, from_page=pno, to_page=pno)
                suffix=f"pagina_{group[0]+1}" if len(group)==1 else f"selectie_{gi}"
                d.save(os.path.join(folder,f"{stem}_{suffix}.pdf")); d.close()
            messagebox.showinfo(APP_NAME, "Splitsen/exporteren is voltooid.")
        except Exception as e: messagebox.showerror("Splitsen", f"Ongeldig bereik of fout bij opslaan.\n\n{e}")

    def add_watermark(self):
        t = self.current()
        if not t:
            messagebox.showinfo("Watermerk", "Open eerst een PDF.")
            return
        text = simpledialog.askstring("Watermerk", "Tekst voor het watermerk:", initialvalue="CONCEPT")
        if not text:
            return
        all_pages = messagebox.askyesno("Watermerk", "Watermerk op alle pagina's?\n\nKies Nee voor alleen de huidige pagina.")
        try:
            pages = range(t.page_count) if all_pages else [t.page_index]
            for pno in pages:
                page = t.doc[pno]
                r = page.rect
                font_size = max(18, min(42, r.width / max(10, len(text) * 0.55)))
                box = fitz.Rect(r.x0 + 40, r.y0 + r.height * 0.44, r.x1 - 40, r.y0 + r.height * 0.60)
                page.insert_textbox(box, text, fontsize=font_size, fontname="helv", color=(0.52,0.57,0.64), align=1, overlay=True, fill_opacity=0.24)
            t.mark_modified()
            t.render()
            t.refresh_thumbnails()
            self.status.set("Watermerk toegevoegd. Druk Ctrl+S om op te slaan.")
        except Exception as e:
            messagebox.showerror("Watermerk", str(e))

    def add_page_numbers(self):
        t = self.current()
        if not t:
            messagebox.showinfo("Paginanummers", "Open eerst een PDF.")
            return
        start = simpledialog.askinteger("Paginanummers", "Beginnen met nummer:", initialvalue=1, minvalue=0)
        if start is None:
            return
        try:
            for pno in range(t.page_count):
                page = t.doc[pno]
                r = page.rect
                box = fitz.Rect(r.x0 + 36, r.y1 - 34, r.x1 - 36, r.y1 - 12)
                page.insert_textbox(box, str(start + pno), fontsize=9, fontname="helv", color=(0.32,0.36,0.42), align=1, overlay=True)
            t.mark_modified()
            t.render()
            t.refresh_thumbnails()
            self.status.set("Paginanummers toegevoegd. Druk Ctrl+S om op te slaan.")
        except Exception as e:
            messagebox.showerror("Paginanummers", str(e))

    def export_pages_as_images(self):
        t = self.current()
        if not t:
            messagebox.showinfo("Exporteren", "Open eerst een PDF.")
            return
        folder = filedialog.askdirectory(title="Map voor PNG-afbeeldingen")
        if not folder:
            return
        dpi = simpledialog.askinteger("PNG export", "Resolutie in DPI (150-600):", initialvalue=200, minvalue=72, maxvalue=600)
        if not dpi:
            return
        current_only = messagebox.askyesno("PNG export", "Alleen de huidige pagina exporteren?\n\nKies Nee voor het hele document.")
        pages = [t.page_index] if current_only else list(range(t.page_count))
        try:
            scale = dpi / 72.0
            stem = os.path.splitext(os.path.basename(t.path))[0]
            for pno in pages:
                pix = t.doc[pno].get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                pix.save(os.path.join(folder, f"{stem}_pagina_{pno+1:03d}.png"))
            self.status.set(f"{len(pages)} pagina('s) als PNG geëxporteerd.")
            messagebox.showinfo("PNG export", f"Klaar. {len(pages)} afbeelding(en) opgeslagen.")
        except Exception as e:
            messagebox.showerror("PNG export", str(e))

    def export_text(self):
        t = self.current()
        if not t:
            messagebox.showinfo("Tekst exporteren", "Open eerst een PDF.")
            return
        out = filedialog.asksaveasfilename(defaultextension=".txt", initialfile=os.path.splitext(os.path.basename(t.path))[0] + "_tekst.txt", filetypes=[("Tekst", "*.txt")])
        if not out:
            return
        current_only = messagebox.askyesno("Tekst exporteren", "Alleen tekst van de huidige pagina?\n\nKies Nee voor het hele document.")
        try:
            pages = [t.page_index] if current_only else range(t.page_count)
            chunks=[]
            for pno in pages:
                chunks.append(f"--- Pagina {pno+1} ---\n" + t.doc[pno].get_text("text").strip())
            with open(out, "w", encoding="utf-8") as f:
                f.write("\n\n".join(chunks))
            self.status.set("Tekst geëxporteerd.")
        except Exception as e:
            messagebox.showerror("Tekst exporteren", str(e))

    def optimize_pdf(self):
        t = self.current()
        if not t:
            messagebox.showinfo("Optimaliseren", "Open eerst een PDF.")
            return
        out = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile=os.path.splitext(os.path.basename(t.path))[0] + "_geoptimaliseerd.pdf", filetypes=[("PDF", "*.pdf")])
        if not out:
            return
        try:
            # Opslaan via een tijdelijke kopie voorkomt overschrijven van het geopende bestand.
            t.doc.save(out, garbage=4, deflate=True, clean=True)
            try:
                old_size = os.path.getsize(t.path)
                new_size = os.path.getsize(out)
                diff = old_size - new_size
                info = f"Geoptimaliseerde PDF opgeslagen.\n\nOud: {old_size/1024/1024:.2f} MB\nNieuw: {new_size/1024/1024:.2f} MB"
                if diff > 0:
                    info += f"\nBespaard: {diff/1024/1024:.2f} MB"
            except Exception:
                info = "Geoptimaliseerde PDF opgeslagen."
            messagebox.showinfo("PDF optimaliseren", info)
            self.status.set("Geoptimaliseerde PDF opgeslagen.")
        except Exception as e:
            messagebox.showerror("PDF optimaliseren", str(e))

    def clear_recent(self):
        if not messagebox.askyesno("Recente documenten", "De lijst met recente documenten wissen?"):
            return
        self.settings["recent"] = []
        save_settings(self.settings)
        self.status.set("Recente documenten gewist.")
        # Startpagina vernieuwen wanneer die zichtbaar is.
        if not self.current():
            for tab_id, val in list(self.tabs.items()):
                if val is None:
                    try:
                        self.nb.forget(tab_id)
                    except Exception:
                        pass
                    self.tabs.pop(tab_id, None)
            self.show_welcome()

    def print_pdf(self):
        """Print rechtstreeks via Windows GDI; geen PDF-bestandskoppeling nodig."""
        t = self.current()
        if not t:
            messagebox.showwarning("Printen", "Open eerst een PDF-document en probeer daarna opnieuw.")
            return
        self.status.set("Afdrukvenster openen...")
        try:
            self.update_idletasks()
        except Exception:
            pass
        if os.name != "nt":
            messagebox.showerror("Printen", "Direct printen is beschikbaar op Windows.")
            return
        try:
            import win32print, win32ui
            from PIL import ImageWin
        except Exception as e:
            messagebox.showerror(
                "Printen",
                "De Windows-printmodule ontbreekt. Installeer/repareer ABEL PDF Pro v4.4.3.\n\n" + str(e)
            )
            return

        try:
            flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
            raw = win32print.EnumPrinters(flags)
            printers = sorted({p[2] for p in raw if len(p) > 2 and p[2]})
            try:
                default_printer = win32print.GetDefaultPrinter()
            except Exception:
                default_printer = printers[0] if printers else ""
            if default_printer and default_printer not in printers:
                printers.insert(0, default_printer)
            if not printers:
                messagebox.showerror("Printen", "Windows heeft geen printer gevonden.")
                return
        except Exception as e:
            messagebox.showerror("Printen", f"Printers konden niet worden opgevraagd.\n{e}")
            return

        dlg = tk.Toplevel(self)
        dlg.title("Afdrukken")
        dlg.geometry("550x455")
        dlg.resizable(False, False)
        dlg.transient(self)
        try:
            dlg.lift()
            dlg.attributes("-topmost", True)
            dlg.after(250, lambda: dlg.attributes("-topmost", False))
            dlg.focus_force()
        except Exception:
            pass
        dlg.grab_set()
        body = ttk.Frame(dlg, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Printer", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        printer_row = ttk.Frame(body)
        printer_row.pack(fill="x", pady=(5, 4))
        printer_var = tk.StringVar(value=default_printer or printers[0])
        cb = ttk.Combobox(printer_row, textvariable=printer_var, values=printers, state="readonly", width=52)
        cb.pack(side="left", fill="x", expand=True)
        def refresh_printers():
            try:
                flags2 = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
                raw2 = win32print.EnumPrinters(flags2)
                names = sorted({p[2] for p in raw2 if len(p) > 2 and p[2]})
                try:
                    dp = win32print.GetDefaultPrinter()
                except Exception:
                    dp = ""
                if dp and dp not in names:
                    names.insert(0, dp)
                cb["values"] = names
                if dp:
                    printer_var.set(dp)
                    default_label.config(text=f"Windows-standaardprinter: {dp}")
                elif names:
                    if printer_var.get() not in names:
                        printer_var.set(names[0])
                    default_label.config(text="Geen Windows-standaardprinter ingesteld; kies een printer.")
                else:
                    printer_var.set("")
                    default_label.config(text="Geen printer gevonden. Voeg eerst een printer toe in Windows.")
            except Exception as exc:
                default_label.config(text=f"Printerlijst vernieuwen mislukt: {exc}")
        ttk.Button(printer_row, text="Vernieuwen", command=refresh_printers).pack(side="left", padx=(8,0))
        default_label = ttk.Label(body, text=(f"Windows-standaardprinter: {default_printer}" if default_printer else "Geen Windows-standaardprinter ingesteld; kies een printer."), foreground="#555555")
        default_label.pack(anchor="w", pady=(0, 12))
        ttk.Label(body, text="Afdrukbereik", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        range_var = tk.StringVar(value="all")
        ttk.Radiobutton(body, text=f"Alle pagina's ({t.page_count})", variable=range_var, value="all").pack(anchor="w", pady=(5,0))
        ttk.Radiobutton(body, text=f"Huidige pagina ({t.page_index + 1})", variable=range_var, value="current").pack(anchor="w")
        ttk.Radiobutton(body, text="Pagina's:", variable=range_var, value="range").pack(anchor="w")
        range_entry = ttk.Entry(body, width=35)
        range_entry.pack(anchor="w", padx=(25, 0))
        ttk.Label(body, text="Voorbeeld: 1,3-5", foreground="#555555").pack(anchor="w", padx=(25, 0))
        quality_row = ttk.Frame(body)
        quality_row.pack(fill="x", pady=(12, 0))
        ttk.Label(quality_row, text="Afdrukkwaliteit:").pack(side="left")
        quality_var = tk.StringVar(value="normaal")
        ttk.Combobox(quality_row, textvariable=quality_var, values=("concept", "normaal", "hoog"), state="readonly", width=12).pack(side="left", padx=8)
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(18, 0))
        ttk.Label(row, text="Aantal exemplaren:").pack(side="left")
        copies_var = tk.IntVar(value=1)
        tk.Spinbox(row, from_=1, to=99, textvariable=copies_var, width=5).pack(side="left", padx=8)
        ttk.Label(body, text="ABEL print rechtstreeks via Windows; Edge of Adobe is niet nodig.", foreground="#555555").pack(anchor="w", pady=(16,0))
        result = {"ok": False}
        def accept():
            try:
                result["pages"] = ([t.page_index] if range_var.get() == "current"
                                   else parse_page_range(range_entry.get(), t.page_count) if range_var.get() == "range"
                                   else list(range(t.page_count)))
                result["copies"] = int(copies_var.get())
                if not 1 <= result["copies"] <= 99:
                    raise ValueError("Kies 1 tot 99 exemplaren.")
            except (ValueError, tk.TclError) as exc:
                messagebox.showerror("Afdrukbereik", str(exc), parent=dlg)
                return
            result["ok"] = True
            dlg.destroy()
        buttons = ttk.Frame(body)
        buttons.pack(side="bottom", fill="x")
        ttk.Button(buttons, text="Annuleren", command=dlg.destroy).pack(side="right")
        ttk.Button(buttons, text="Afdrukken", command=accept).pack(side="right", padx=(0,8))
        dlg.protocol("WM_DELETE_WINDOW", dlg.destroy)
        self.wait_window(dlg)
        if not result["ok"]:
            return

        printer_name = printer_var.get().strip()
        if not printer_name:
            messagebox.showerror("Printen", "Kies eerst een printer. Windows heeft momenteel geen beschikbare printer doorgegeven.")
            return
        pages = result["pages"]
        copies = result["copies"]
        try:
            hdc = win32ui.CreateDC()
            hdc.CreatePrinterDC(printer_name)
            printable_w = hdc.GetDeviceCaps(8)   # HORZRES
            printable_h = hdc.GetDeviceCaps(10) # VERTRES
            hdc.StartDoc(f"ABEL PDF Pro - {os.path.basename(t.path)}")
            for _copy in range(copies):
                for page_no in pages:
                    page = t.doc.load_page(page_no)
                    factor = print_dpi(quality_var.get()) / 72
                    pix = page.get_pixmap(matrix=fitz.Matrix(factor, factor), alpha=False)
                    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                    out_w, out_h = fit_to_page(img.width, img.height, printable_w, printable_h)
                    x = max(0, (printable_w - out_w) // 2)
                    y = max(0, (printable_h - out_h) // 2)
                    hdc.StartPage()
                    dib = ImageWin.Dib(img)
                    dib.draw(hdc.GetHandleOutput(), (x, y, x + out_w, y + out_h))
                    hdc.EndPage()
            hdc.EndDoc()
            hdc.DeleteDC()
            self.status.set(f"Afdrukopdracht naar {printer_name} verzonden.")
        except Exception as e:
            try:
                hdc.AbortDoc()
                hdc.DeleteDC()
            except Exception:
                pass
            messagebox.showerror("Printen", f"Afdrukken is mislukt.\n\nPrinter: {printer_name}\n{e}")

    def document_properties(self):
        t = self.current()
        if not t: return
        meta = t.doc.metadata or {}
        text = "\n".join([
            f"Bestand: {os.path.basename(t.path)}", f"Locatie: {t.path}", f"Pagina's: {t.page_count}",
            f"PDF-formaat: {meta.get('format','')}", f"Titel: {meta.get('title','')}", f"Auteur: {meta.get('author','')}",
            f"Onderwerp: {meta.get('subject','')}", f"Trefwoorden: {meta.get('keywords','')}"
        ])
        messagebox.showinfo("Documenteigenschappen", text)

    def edit_metadata(self):
        t = self.current()
        if not t:
            return
        meta = dict(t.doc.metadata or {})
        win = tk.Toplevel(self)
        win.title("PDF-metadata bewerken")
        win.geometry("620x410")
        win.transient(self)
        win.grab_set()
        body = ttk.Frame(win, padding=18)
        body.pack(fill="both", expand=True)
        fields = [
            ("Titel", "title"), ("Auteur", "author"), ("Onderwerp", "subject"),
            ("Trefwoorden", "keywords"), ("Maker", "creator")
        ]
        vars_ = {}
        for row, (label, key) in enumerate(fields):
            ttk.Label(body, text=label).grid(row=row, column=0, sticky="w", padx=(0,12), pady=7)
            v = tk.StringVar(value=meta.get(key, "") or "")
            vars_[key] = v
            ttk.Entry(body, textvariable=v, width=58).grid(row=row, column=1, sticky="ew", pady=7)
        body.columnconfigure(1, weight=1)
        ttk.Label(body, text="Deze gegevens worden in de PDF zelf opgeslagen.", foreground="#607086").grid(row=len(fields), column=0, columnspan=2, sticky="w", pady=(12,16))
        buttons = ttk.Frame(body)
        buttons.grid(row=len(fields)+1, column=0, columnspan=2, sticky="e")
        def apply_meta():
            try:
                newmeta = dict(t.doc.metadata or {})
                for key, var in vars_.items():
                    newmeta[key] = var.get().strip()
                newmeta["producer"] = f"{APP_NAME} {VERSION}"
                t.doc.set_metadata(newmeta)
                t.mark_modified()
                self.status.set("PDF-metadata bijgewerkt. Druk Ctrl+S om op te slaan.")
                win.destroy()
            except Exception as e:
                messagebox.showerror("Metadata", str(e), parent=win)
        ttk.Button(buttons, text="Annuleren", command=win.destroy).pack(side="right", padx=(8,0))
        ttk.Button(buttons, text="Toepassen", command=apply_meta, style="Primary.TButton").pack(side="right")

    def _tesseract_path(self):
        bundled = resource_path("ocr/tesseract.exe")
        if os.path.isfile(bundled):
            return bundled
        p = shutil.which("tesseract")
        if p:
            return p
        candidates = [
            os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Tesseract-OCR", "tesseract.exe"),
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Tesseract-OCR", "tesseract.exe")
        ]
        return next((x for x in candidates if os.path.isfile(x)), None)

    def _ensure_ocr(self):
        tess = self._tesseract_path()
        if not tess:
            raise RuntimeError(edition.missing_ocr())
        try:
            import pytesseract
        except Exception:
            raise RuntimeError("Een onderdeel voor tekstherkenning ontbreekt. Installeer ABEL PDF Pro opnieuw.")
        pytesseract.pytesseract.tesseract_cmd = tess
        return pytesseract

    def _available_ocr_languages(self):
        try:
            pt = self._ensure_ocr()
            directory = os.path.join(os.path.dirname(self._tesseract_path()),"tessdata")
            return set(pt.get_languages(config='--tessdata-dir "'+directory+'"'))
        except Exception:
            return set()

    def _ocr_language_candidates(self):
        mode = self.settings.get("ocr_language", "auto")
        available = self._available_ocr_languages()
        preferred = {
            "auto": ["nld+eng", "nld", "eng"],
            "nld+eng": ["nld+eng", "nld", "eng"],
            "nld": ["nld", "eng"],
            "eng": ["eng", "nld"],
        }.get(mode, ["nld+eng", "nld", "eng"])
        result=[]
        for lang in preferred:
            parts=lang.split("+")
            if all(x in available for x in parts):
                result.append(lang)
        if not result:
            if "eng" in available: result.append("eng")
            elif available: result.append(sorted(available)[0])
        return result

    def _prepare_ocr_image(self, page, dpi=None):
        dpi = int(dpi or self.settings.get("ocr_dpi", 300))
        dpi = max(150, min(600, dpi))
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        if self.settings.get("ocr_preprocess", True):
            img = ImageOps.grayscale(img)
            img = ImageOps.autocontrast(img, cutoff=1)
            img = img.filter(ImageFilter.SHARPEN)
        if self.settings.get("ocr_auto_rotate", True):
            try:
                pt = self._ensure_ocr()
                osd = pt.image_to_osd(img, config="--psm 0")
                m = re.search(r"Rotate:\s*(\d+)", osd)
                if m:
                    angle = int(m.group(1)) % 360
                    if angle in (90, 180, 270):
                        img = img.rotate(360-angle, expand=True)
            except Exception:
                pass
        return img

    def ocr_status(self):
        p = self._tesseract_path()
        if not p:
            messagebox.showwarning("OCR-status", edition.missing_ocr())
            return
        langs = sorted(self._available_ocr_languages())
        langtxt = ", ".join(langs) if langs else "onbekend"
        messagebox.showinfo("OCR-status", f"Tesseract OCR gevonden:\n{p}\n\nBeschikbare talen: {langtxt}\nDPI: {self.settings.get('ocr_dpi',300)}\nVoorbewerking: {'aan' if self.settings.get('ocr_preprocess', True) else 'uit'}\nAuto-draaien: {'aan' if self.settings.get('ocr_auto_rotate', True) else 'uit'}\nTekstpagina's overslaan: {'aan' if self.settings.get('ocr_skip_text_pages', True) else 'uit'}")

    def ocr_settings_dialog(self):
        win=tk.Toplevel(self)
        win.title("OCR-instellingen")
        win.geometry("560x470")
        win.transient(self); win.grab_set()
        body=ttk.Frame(win,padding=20); body.pack(fill="both",expand=True)
        ttk.Label(body,text="OCR-instellingen",font=("Segoe UI Semibold",16)).grid(row=0,column=0,columnspan=2,sticky="w",pady=(0,18))
        ttk.Label(body,text="Resolutie (DPI)").grid(row=1,column=0,sticky="w",pady=8)
        dpi_var=tk.StringVar(value=str(self.settings.get("ocr_dpi",300)))
        ttk.Combobox(body,textvariable=dpi_var,values=("200","300","400","500"),state="readonly",width=18).grid(row=1,column=1,sticky="ew",pady=8)
        ttk.Label(body,text="Taal").grid(row=2,column=0,sticky="w",pady=8)
        lang_var=tk.StringVar(value=self.settings.get("ocr_language","auto"))
        combo=ttk.Combobox(body,textvariable=lang_var,state="readonly",width=24)
        combo["values"]=("auto","nld+eng","nld","eng")
        combo.grid(row=2,column=1,sticky="ew",pady=8)
        pre_var=tk.BooleanVar(value=bool(self.settings.get("ocr_preprocess",True)))
        ttk.Checkbutton(body,text="Scan automatisch verbeteren (grijs, contrast en verscherping)",variable=pre_var).grid(row=3,column=0,columnspan=2,sticky="w",pady=(12,6))
        rotate_var=tk.BooleanVar(value=bool(self.settings.get("ocr_auto_rotate",True)))
        ttk.Checkbutton(body,text="Tekstoriëntatie automatisch herkennen en draaien",variable=rotate_var).grid(row=4,column=0,columnspan=2,sticky="w",pady=6)
        skip_var=tk.BooleanVar(value=bool(self.settings.get("ocr_skip_text_pages",True)))
        ttk.Checkbutton(body,text="Bij doorzoekbare PDF pagina's met bestaande tekst overslaan",variable=skip_var).grid(row=5,column=0,columnspan=2,sticky="w",pady=6)
        langs=sorted(self._available_ocr_languages())
        ttk.Label(body,text="Beschikbare Tesseract-talen: "+(", ".join(langs) if langs else "niet gevonden"),wraplength=500,foreground="#607086").grid(row=6,column=0,columnspan=2,sticky="w",pady=(10,18))
        body.columnconfigure(1,weight=1)
        def save():
            self.settings["ocr_dpi"]=int(dpi_var.get())
            self.settings["ocr_language"]=lang_var.get()
            self.settings["ocr_preprocess"]=bool(pre_var.get())
            self.settings["ocr_auto_rotate"]=bool(rotate_var.get())
            self.settings["ocr_skip_text_pages"]=bool(skip_var.get())
            save_settings(self.settings)
            self.status.set("OCR-instellingen opgeslagen.")
            win.destroy()
        buttons=ttk.Frame(body); buttons.grid(row=7,column=0,columnspan=2,sticky="e")
        ttk.Button(buttons,text="Annuleren",command=win.destroy).pack(side="right",padx=(8,0))
        ttk.Button(buttons,text="Opslaan",command=save,style="Primary.TButton").pack(side="right")

    def _ocr_page_text(self, t, pno):
        pt = self._ensure_ocr()
        img = self._prepare_ocr_image(t.doc[pno])
        candidates = self._ocr_language_candidates()
        if not candidates:
            raise RuntimeError("Geen bruikbaar OCR-taalpakket gevonden. Installeer minimaal Engels of Nederlands voor Tesseract.")
        last_error=None
        for lang in candidates:
            try:
                return pt.image_to_string(img, lang=lang, config="--oem 3 --psm 3")
            except Exception as e:
                last_error=e
        raise RuntimeError(f"OCR kon geen beschikbaar taalpakket gebruiken: {last_error}")

    def ocr_current_page(self):
        t=self._require_pdf("OCR huidige pagina")
        if not t: return
        self.status.set("OCR bezig op huidige pagina..."); self.update_idletasks()
        try:
            text=self._ocr_page_text(t,t.page_index)
            win=tk.Toplevel(self); win.title(f"OCR resultaat - pagina {t.page_index+1}"); win.geometry("900x650")
            try:
                win.transient(self); win.lift(); win.focus_force()
            except Exception:
                pass
            top=ttk.Frame(win,padding=(10,10,10,0)); top.pack(fill="x")
            ttk.Label(top,text=f"OCR pagina {t.page_index+1}",font=("Segoe UI Semibold",12)).pack(side="left")
            box=tk.Text(win,wrap="word",font=("Segoe UI",10),undo=True); box.pack(fill="both",expand=True,padx=10,pady=10); box.insert("1.0",text)
            btns=ttk.Frame(win,padding=(10,0,10,10)); btns.pack(fill="x")
            def copy_text():
                self.clipboard_clear(); self.clipboard_append(box.get("1.0","end-1c")); self.status.set("OCR-tekst gekopieerd.")
            ttk.Button(btns,text="Kopiëren",command=copy_text).pack(side="left")
            ttk.Button(btns,text="Tekst opslaan...",command=lambda:self._save_text(box.get("1.0","end-1c"))).pack(side="left",padx=6)
            ttk.Button(btns,text="Sluiten",command=win.destroy).pack(side="right")
            self.status.set("OCR gereed.")
        except Exception as e:
            self.status.set("OCR niet uitgevoerd."); messagebox.showerror("OCR",str(e))

    def _save_text(self,text):
        out=filedialog.asksaveasfilename(defaultextension=".txt",filetypes=[("Tekstbestand","*.txt")])
        if out:
            with open(out,"w",encoding="utf-8") as f: f.write(text)

    def _run_background_job(self, title, total, worker, on_success=None):
        """Draai zwaar PDF/OCR-werk buiten de Tk-hoofdthread met voortgang en annuleren."""
        q = queue.Queue()
        cancel = threading.Event()
        if not hasattr(self,"_ocr_cancel_events"): self._ocr_cancel_events = []
        self._ocr_cancel_events.append(cancel)
        win = tk.Toplevel(self)
        win.title(title)
        win.geometry("650x230")
        win.resizable(False, False)
        win.transient(self)
        try:
            win.lift(); win.focus_force()
        except Exception:
            pass
        body = ttk.Frame(win, padding=18); body.pack(fill="both", expand=True)
        ttk.Label(body, text=title, font=("Segoe UI Semibold", 13)).pack(anchor="w")
        msg = tk.StringVar(value="Voorbereiden...")
        ttk.Label(body, textvariable=msg, wraplength=610).pack(anchor="w", pady=(10, 8))
        bar = ttk.Progressbar(body, mode="determinate", maximum=max(1,total), value=0)
        bar.pack(fill="x")
        started = time.monotonic(); progress_state = {"done":0, "baseline":None}
        from job_feedback import progress_label, friendly_error
        pct = tk.StringVar(value=progress_label(0,total,0))
        ttk.Label(body, textvariable=pct).pack(anchor="e", pady=(4, 8))
        buttons = ttk.Frame(body); buttons.pack(fill="x")
        cancel_btn = ttk.Button(buttons, text="Annuleren", command=cancel.set)
        cancel_btn.pack(side="right")
        win.protocol("WM_DELETE_WINDOW", cancel.set)
        self._background_jobs += 1

        def progress(done, text=None):
            q.put(("progress", done, text or ""))

        def run():
            try:
                result = worker(progress, cancel)
                q.put(("cancelled" if cancel.is_set() else "done", result))
            except Exception as e:
                q.put(("error", e, traceback.format_exc()))

        threading.Thread(target=run, name="ABEL-PDF-Worker", daemon=True).start()

        def finish():
            if cancel in self._ocr_cancel_events: self._ocr_cancel_events.remove(cancel)
            self._background_jobs = max(0, self._background_jobs - 1)
            try: win.destroy()
            except Exception: pass

        def poll():
            try:
                while True:
                    item = q.get_nowait()
                    kind = item[0]
                    if kind == "progress":
                        done = int(item[1]); bar["value"] = done
                        progress_state["done"] = done
                        if progress_state["baseline"] is None:progress_state["baseline"] = done
                        if item[2]: msg.set(item[2])
                    elif kind == "done":
                        finish()
                        if on_success: on_success(item[1])
                        return
                    elif kind == "cancelled":
                        finish(); self.status.set(f"{title} gestopt. Hervat OCR met dezelfde bron, instellingen en uitvoernaam.")
                        return
                    elif kind == "error":
                        try:
                            os.makedirs(CONFIG_DIR, exist_ok=True)
                            with open(LOG_FILE, "a", encoding="utf-8") as f:
                                f.write("\n" + item[2] + "\n")
                        except Exception: pass
                        finish(); self.status.set(f"{title} mislukt.")
                        messagebox.showerror(title, friendly_error(item[1]))
                        return
            except queue.Empty:
                pass
            pct.set(progress_label(progress_state["done"],total,time.monotonic()-started,progress_state["baseline"] or 0))
            if cancel.is_set():
                msg.set("Annuleren… wacht tot de taak veilig is gestopt.")
                cancel_btn.configure(state="disabled")
            win.after(100, poll)
        win.after(100, poll)

    def ocr_document_to_searchable_pdf(self):
        t=self._require_pdf("Doorzoekbare OCR-PDF")
        if not t: return
        out=filedialog.asksaveasfilename(defaultextension=".pdf",initialfile=os.path.splitext(os.path.basename(t.path))[0]+"_OCR_doorzoekbaar.pdf",filetypes=[("PDF","*.pdf")])
        if not out: return
        try:
            pt=self._ensure_ocr(); langs=self._ocr_language_candidates()
            if not langs: raise RuntimeError("Geen bruikbaar OCR-taalpakket gevonden.")
            snapshot=t.doc.tobytes(garbage=0, deflate=False, no_new_id=True)
            total=t.page_count
        except Exception as e:
            messagebox.showerror("OCR",str(e)); return
        tmp=out+".tmp.pdf"
        settings=dict(self.settings)
        def worker(progress, cancel):
            return make_searchable(snapshot, out, self._tesseract_path(), langs[0], progress, cancel)
        def done(_):
            self.status.set("Doorzoekbare OCR-PDF opgeslagen.")
            messagebox.showinfo("OCR","Doorzoekbare OCR-PDF is gemaakt.\n\nDe tekstlaag kan nu worden gezocht en geselecteerd.")
        self.status.set("OCR draait op de achtergrond...")
        self._run_background_job("Doorzoekbare OCR-PDF", total, worker, done)

    def ocr_batch(self):
        paths = filedialog.askopenfilenames(title="Kies PDF's voor OCR", filetypes=[("PDF", "*.pdf")])
        if not paths:
            return
        folder = filedialog.askdirectory(title="Kies een map voor de doorzoekbare PDF's en het rapport")
        if not folder:
            return
        try:
            pt = self._ensure_ocr()
            langs = self._ocr_language_candidates()
            if not langs:
                raise RuntimeError("Installeer eerst een Nederlands of Engels Tesseract-taalpakket.")
        except Exception as exc:
            messagebox.showerror("OCR", str(exc), parent=self)
            return

        def worker(progress, cancel):
            report = []
            for idx, path in enumerate(paths):
                if cancel.is_set():
                    break
                name = os.path.basename(path)
                progress(idx, f"{idx+1}/{len(paths)}: {name}")
                out = os.path.join(folder, os.path.splitext(name)[0] + "_OCR.pdf")
                serial = 2
                while os.path.exists(out):
                    out = os.path.join(folder, os.path.splitext(name)[0] + f"_OCR_{serial}.pdf")
                    serial += 1
                tmp = out + ".tmp"
                src = result = None
                page_lines = []
                try:
                    src = fitz.open(path)
                    if src.needs_pass:
                        raise RuntimeError("PDF is met een wachtwoord beveiligd")
                    result = fitz.open()
                    for page_no in range(len(src)):
                        if cancel.is_set():
                            break
                        page = src[page_no]
                        if self.settings.get("ocr_skip_text_pages", True) and len(page.get_text("text").strip()) >= 20:
                            result.insert_pdf(src, from_page=page_no, to_page=page_no)
                            page_lines.append(f"BESTAANDE TEKST | {name} | pagina {page_no+1} | niet opnieuw ge-OCR'd")
                            continue
                        image = self._prepare_ocr_image(page)
                        error = None
                        for language in langs:
                            try:
                                blob = pt.image_to_pdf_or_hocr(image, extension="pdf", lang=language, config="--oem 3 --psm 3")
                                one = fitz.open(stream=blob, filetype="pdf")
                                quality = ocr_page_quality(one[0].get_text("text"))
                                page_lines.append(f"{quality} | {name} | pagina {page_no+1} | OCR-taal {language}")
                                result.insert_pdf(one)
                                one.close()
                                break
                            except Exception as exc:
                                error = exc
                        else:
                            raise RuntimeError(f"Pagina {page_no+1}: {error}")
                    if cancel.is_set():
                        report.append(f"GEANNULEERD | {name}")
                        break
                    result.save(tmp, garbage=4, deflate=True)
                    with fitz.open(tmp) as check:
                        if len(check) != len(src):
                            raise RuntimeError("Paginatelling van uitvoer wijkt af")
                    os.replace(tmp, out)
                    report.append(f"OK | {name} | {len(src)} pagina's | {out}")
                    report.extend(page_lines)
                except Exception as exc:
                    report.append(f"FOUT | {name} | {exc}")
                    report.extend(page_lines)
                finally:
                    if result is not None: result.close()
                    if src is not None: src.close()
                    if os.path.exists(tmp): os.remove(tmp)
                progress(idx+1, f"{idx+1}/{len(paths)} verwerkt")
            report_path = os.path.join(folder, "ABEL_OCR_rapport_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".txt")
            with open(report_path, "w", encoding="utf-8") as f:
                f.write("ABEL PDF Pro OCR rapport\n" + "\n".join(report) + "\n")
            return report_path, report

        def done(result):
            report_path, lines = result
            errors = sum(line.startswith("FOUT") for line in lines)
            successes = sum(line.startswith("OK |") for line in lines)
            review = sum(line.startswith("CONTROLEREN |") for line in lines)
            messagebox.showinfo("OCR-rapport", f"{successes} bestanden gelukt, {errors} fouten; {review} pagina's handmatig controleren.\nRapport: {report_path}", parent=self)
        self._run_background_job("Meerdere PDF's OCR'en", len(paths), worker, done)

    def ocr_document_to_text(self):
        t=self._require_pdf("OCR document naar tekst")
        if not t:return
        out=filedialog.asksaveasfilename(defaultextension=".txt",initialfile=os.path.splitext(os.path.basename(t.path))[0]+"_OCR.txt",filetypes=[("Tekstbestand","*.txt")])
        if not out:return
        try:
            pt=self._ensure_ocr(); langs=self._ocr_language_candidates()
            if not langs: raise RuntimeError("Geen bruikbaar OCR-taalpakket gevonden.")
            snapshot=t.doc.tobytes(garbage=0, deflate=False, no_new_id=True); total=t.page_count
        except Exception as e:
            messagebox.showerror("OCR",str(e)); return
        tmp=out+".tmp"
        def worker(progress, cancel):
            src=fitz.open(stream=snapshot,filetype="pdf")
            try:
                with open(tmp,"w",encoding="utf-8") as f:
                    for i in range(len(src)):
                        if cancel.is_set(): break
                        progress(i, f"Pagina {i+1}/{len(src)} lezen...")
                        text=src[i].get_text("text").strip()
                        if not text:
                            img=self._prepare_ocr_image(src[i])
                            last=None; text=""
                            for lang in langs:
                                try:
                                    text=pt.image_to_string(img,lang=lang,config="--oem 3 --psm 3"); break
                                except Exception as e: last=e
                            if not text and last: raise RuntimeError(f"OCR mislukt op pagina {i+1}: {last}")
                        f.write(f"\n\n===== PAGINA {i+1} =====\n\n{text}")
                        progress(i+1, f"Pagina {i+1}/{len(src)} gereed")
                if cancel.is_set():
                    try: os.remove(tmp)
                    except Exception: pass
                    return None
                os.replace(tmp,out); return out
            finally:
                src.close()
        def done(_):
            self.status.set("OCR-documenttekst opgeslagen.")
            messagebox.showinfo("OCR","OCR/tekstextractie is opgeslagen.")
        self.status.set("OCR draait op de achtergrond...")
        self._run_background_job("OCR-document naar tekst", total, worker, done)

    def ocr_analyze_document(self):
        t=self._require_pdf("Slimme OCR-controle")
        if not t: return
        try:
            total=t.page_count
            with_text=0
            likely_scans=0
            chars=0
            for i in range(total):
                txt=t.doc[i].get_text("text").strip()
                chars += len(txt)
                if len(txt) >= 20:
                    with_text += 1
                else:
                    likely_scans += 1
            pct = int((with_text/total)*100) if total else 0
            if likely_scans == 0:
                advice = "OCR is waarschijnlijk niet nodig."
            elif likely_scans >= max(1,total//2):
                advice = "OCR is sterk aanbevolen."
            else:
                advice = "OCR kan nuttig zijn voor een deel van het document."
            messagebox.showinfo("Slimme OCR-controle",
                f"Pagina's: {total}\nPagina's met tekst: {with_text} ({pct}%)\nWaarschijnlijke scans: {likely_scans}\nGevonden teksttekens: {chars:,}\n\n{advice}\n\nTip: gebruik 'doorzoekbare PDF' met 'tekstpagina's overslaan' om alleen scans te OCR'en.")
        except Exception as e:
            messagebox.showerror("Slimme OCR-controle", str(e))

    def on_close(self):
        self.save_session()
        for event in getattr(self,"_ocr_cancel_events",[]): event.set()
        self.stop_read_aloud()
        for tab in [v for v in list(self.tabs.values()) if isinstance(v, PdfTab)]:
            if tab.modified and not self._ask_save_if_modified(tab):
                return
        for tab in [v for v in list(self.tabs.values()) if isinstance(v, PdfTab)]:
            try:
                tab.cleanup()
            except Exception:
                pass
        from pdf_workers import stop_ocr_workers
        stop_ocr_workers()
        self.destroy()


from ocr_ui import install_ocr
install_ocr(App)
from ocr_audit_ui import install_ocr_audit
install_ocr_audit(App)
from archive_install import install_archive
install_archive(App)

if __name__ == "__main__":
    if "--abel-worker" in sys.argv:
        from pdf_workers import worker_main
        worker_main(sys.argv[2],sys.argv[3]); sys.exit(0)
    if "--v5-test" in sys.argv:
        import tempfile
        report = Path(sys.argv[-1])
        CONFIG_DIR = str(report.parent / "settings")
        CONFIG_FILE = os.path.join(CONFIG_DIR, "settings.json")
        RECOVERY_DIR = os.path.join(CONFIG_DIR, "recovery")
        App.first_run_pdf_association = lambda self: None
        App.check_recovery_files = lambda self: None
        App.restore_last_session = lambda self: None
        try:
            root = App(); root.withdraw()
            assert root.title() == "ABEL PDF Pro 5.6.1"
            root.update()
            from heading_numbers import discover_headings, renumber_headings
            styled = fitz.open(); page = styled.new_page()
            page.insert_text((50,100), 'Originele titel', fontname='tibo', fontsize=24, color=(.7,.1,.2))
            replace_selected_text(styled,0,page.search_for('Originele titel')[0],'Nieuwe titel')
            span = styled[0].get_text('dict')['blocks'][0]['lines'][0]['spans'][0]
            assert span['size']==24 and 'Bold' in span['font'] and span['color']!=0
            styled.close()
            partial = fitz.open();page=partial.new_page();page.insert_text((50,100),'Oude titel')
            replace_selected_text(partial,0,page.search_for('Oude')[0],'Nieuw')
            assert search_page(partial[0],'Nieuw titel') and 'Nieuw titel' in page_text(partial[0])
            partial.close()
            from form_tools import filled_candidate,list_fields
            form=fitz.open();page=form.new_page();widget=fitz.Widget();widget.field_name='naam';widget.field_type=fitz.PDF_WIDGET_TYPE_TEXT;widget.field_value='Oud';widget.rect=fitz.Rect(30,30,230,60);page.add_widget(widget)
            filled=filled_candidate(form,{'naam':'Nieuw'});assert list_fields(filled)[0]['value']=='Nieuw';assert list_fields(form)[0]['value']=='Oud';filled.close();form.close()
            headings = fitz.open(); page = headings.new_page()
            page.insert_text((50,100),'6. Hoofdstuk',fontname='tibo',fontsize=24)
            page.insert_text((50,150),'Gewone tekst blijft behouden. '*10,fontsize=12)
            plan=discover_headings(headings,1); assert len(plan)==1
            renumber_headings(headings,plan); assert headings[0].search_for('1.',clip=fitz.Rect(49,60,90,120))
            assert search_page(headings[0],'1. Hoofdstuk')
            headings.close()
            with tempfile.TemporaryDirectory() as folder:
                d = fitz.open()
                for i in range(120): d.new_page().insert_text((50,100), f"ABEL pagina {i+1}")
                path = os.path.join(folder, "test.pdf"); d.save(path); d.close()
                from signature_tools import inspect_signatures, signature_backend_available
                assert inspect_signatures(path)==[] and not signature_backend_available()
                t = root.load_pdf(path); root.update(); t.goto(119)
                deadline = time.monotonic()+30
                while 119 not in t._photos and time.monotonic()<deadline:
                    root.update(); time.sleep(.01)
                assert t.page_count == 120 and 119 in t._photos
                root.quick_search.set('ABEL');root.quick_search_document()
                deadline=time.monotonic()+20
                while len(t.search_hits)<120 and time.monotonic()<deadline:root.update();time.sleep(.01)
                assert len(t.search_hits)==120
                root.search_nav(-1);root.update();assert t.page_index==119
                assert t.remember_before_edit()
                assert isinstance(t.history_undo[-1][0],Path)
                t.doc[119].insert_text((50,200),'Hersteltest 52');t.mark_modified()
                assert t.undo_edit() and not t.doc[119].search_for('Hersteltest')
                assert t.redo_edit() and t.doc[119].search_for('Hersteltest')
                assert {"nld", "eng"} <= root._available_ocr_languages()
                scan = fitz.open(); p = scan.new_page(width=500,height=600)
                image = Image.new("RGB",(1000,1200),"white")
                from PIL import ImageDraw, ImageFont
                import io
                ImageDraw.Draw(image).text((60,100),"Nederlands English document",font=ImageFont.truetype("C:/Windows/Fonts/arial.ttf",40),fill="black")
                stream = io.BytesIO(); image.save(stream,format="PNG"); p.insert_image(p.rect,stream=stream.getvalue())
                out = os.path.join(folder,"ocr.pdf")
                from pdf_workers import run_ocr_job
                scanpath=os.path.join(folder,"source-scan.pdf");scan.save(scanpath)
                run_ocr_job(scanpath,out,root._tesseract_path(),"nld+eng",None,threading.Event())
                with fitz.open(out) as check:
                    assert check[0].search_for("English")
                    from ocr_audit import audit_document
                    audit=audit_document(check);assert audit['page_count']==1 and not audit['missing_text_pages']
                    from ocr_correction import list_words,correct_word
                    words=list_words(check[0]);assert words
                    before=check[0].get_pixmap().samples
                    correct_word(check[0],words[0]['id'],'correctietest')
                    assert check[0].search_for('correctietest') and before==check[0].get_pixmap().samples
                t.cleanup(); scan.close()
            root.destroy()
            report.write_text("PASS ABEL 5.6.1 Windows x64 EXE: styled bold24/color replacement, spatial search/copy across partial edits, typed form candidate, bundled heading renumbering and phrase search, OCR quality audit, Tk viewer, 120 pages, disk Undo/Redo, bundled NL/EN OCR, searchable output",encoding="utf-8")
        except Exception:
            report.write_text(traceback.format_exc(),encoding="utf-8"); sys.exit(1)
        sys.exit(0)
    if "--self-test" in sys.argv:
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            check = fitz.open()
            check.new_page().insert_text((50, 50), "ABEL PDF Pro zelftest")
            path = os.path.join(folder, "test.pdf")
            check.save(path)
            check.close()
            with fitz.open(path) as reopened:
                assert "zelftest" in reopened[0].get_text()
        sys.exit(0)
    App().mainloop()

