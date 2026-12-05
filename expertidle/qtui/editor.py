"""Qt text editor with scalable gutter, diagnostics, minimap and code focus."""
from __future__ import annotations
from .theme_runtime import T, TSS, theme_styles, theme_rgba
import re
from array import array
from bisect import bisect_left,bisect_right
from PySide6.QtCore import Qt, QRect, QRectF, Signal, QTimer, QPointF, QSize, Property, QEvent
from PySide6.QtGui import QColor, QPainter, QPen, QFont, QFontMetricsF, QTextCursor, QTextFormat, QTextCharFormat, QSyntaxHighlighter
from PySide6.QtWidgets import QPlainTextEdit, QWidget, QTextEdit, QListWidget, QListWidgetItem, QToolTip
from .design import C, Motion, code_font
from ..documents import Document, comment_text, indent_text
from ..syntax import qt_offset, qt_offsets, python_offset
from ..console_logic import next_indent, align_clause, tokens


from .syntax_bloom import Highlighter


class Gutter(QWidget):
    def __init__(self,editor):
        super().__init__(editor);self.editor=editor;self.setMouseTracking(True)
        self.setToolTip('Щелчок: точка останова. Правый щелчок: условие / число срабатываний.')
    def sizeHint(self):return QSize(self.editor.gutter_width(),0)
    def paintEvent(self,event):self.editor.paint_gutter(event)
    def mousePressEvent(self,event):
        line=self.editor.line_at_y(event.position().y())
        if line:
            self.editor.breakpointClicked.emit(line,event.button()==Qt.MouseButton.RightButton)
    def mouseMoveEvent(self,event):
        line=self.editor.line_at_y(event.position().y());issues=[x['message'] for x in self.editor.diagnostics_at(line)]
        kind=self.editor.git_markers.get(line)
        if kind:issues.append({'added':'Git: добавленная строка','modified':'Git: изменённая строка','deleted':'Git: удалённые строки перед этой позицией'}[kind])
        self.setToolTip('\n'.join(issues) or 'Точка останова • щелчок / правый щелчок для условия')


class InsightLane(QWidget):
    """One bounded paint surface for visible recorded values, never per-row widgets."""
    def __init__(self,editor):
        super().__init__(editor);self.editor=editor;self.setMouseTracking(True);self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName('Live Insights записанного запуска');self.setToolTip('Клик открывает этот записанный шаг в истории выполнения.')
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.fillRect(event.rect(),theme_rgba('detail.0e1725',72))
        font=QFont(self.editor.font());font.setPointSizeF(max(8.,font.pointSizeF()-2.));p.setFont(font);metrics=p.fontMetrics();hitboxes=[];shown=0
        for block,top,height in self.editor.visible_blocks():
            badge=self.editor.insight_badges.get(block.blockNumber()+1)
            if badge is None:continue
            text=badge['text']+('  ×'+str(badge['count']) if badge.get('count',1)>1 else '')
            text=metrics.elidedText(text,Qt.TextElideMode.ElideRight,max(40,self.width()-20));rect=QRectF(4,top+max(1,(height-22)/2),max(40,self.width()-8),22)
            error=badge.get('kind')=='error';fill=QColor(T('error') if error else C['violet']);fill.setAlpha(62 if error else 48)
            border=QColor(T('error') if error else C['cyan']);border.setAlpha(185);p.setPen(QPen(border,1));p.setBrush(fill);p.drawRoundedRect(rect,7,7)
            p.setPen(QColor(T('editor.text')));p.drawText(rect.adjusted(9,0,-7,0),Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft,text)
            hitboxes.append((rect,badge['event_index']));shown+=1
            if shown>=50:break
        self.editor._insight_hitboxes=hitboxes;p.end()
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            for rect,index in self.editor._insight_hitboxes:
                if rect.contains(event.position()):self.editor.insightActivated.emit(index);event.accept();return
        super().mousePressEvent(event)


class DocumentLines:
    """A view of native QTextBlocks, with no second list of source strings."""
    def __init__(self,document):self.document=document
    def __len__(self):return self.document.blockCount()
    def __getitem__(self,index):
        if index<0:index+=len(self)
        if not 0<=index<len(self):raise IndexError(index)
        return self.document.findBlockByNumber(index).text()


class MiniMap(QWidget):
    layersChanged=Signal()
    def __init__(self,editor):
        super().__init__(editor);self.editor=editor;self.dragging=False;self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedWidth(84);self.setMouseTracking(True);self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName('Обзор кода и событий');self.setAccessibleDescription('Клик и перетаскивание прокручивают документ, сохраняя текстовый курсор. ПКМ: слои. Escape: вернуться в редактор.')
        from .minimap import Overview
        self.overview=Overview(self)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.overview.paint(p);p.end()
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:self.dragging=True;self.move_to(event.position().y());event.accept()
        else:super().mousePressEvent(event)
    def mouseMoveEvent(self,event):
        if self.dragging or event.buttons()&Qt.MouseButton.LeftButton:self.move_to(event.position().y())
        else:self.overview.hover_at(event.position().toPoint())
    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:self.dragging=False;event.accept()
        else:super().mouseReleaseEvent(event)
    def move_to(self,y):self.overview.move_to(y)
    def contextMenuEvent(self,event):self.overview.menu(event.globalPos());event.accept()
    def showEvent(self,event):super().showEvent(event);self.overview.shown()
    def hideEvent(self,event):self.dragging=False;self.overview.hidden();super().hideEvent(event)
    def leaveEvent(self,event):self.overview.clear_hover();super().leaveEvent(event)
    def focusInEvent(self,event):super().focusInEvent(event);self.update()
    def focusOutEvent(self,event):self.dragging=False;self.overview.clear_hover();super().focusOutEvent(event);self.update()
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'overview'):self.overview.resized()
    def event(self,event):
        result=super().event(event)
        if event.type()==getattr(QEvent.Type,'DevicePixelRatioChange',None) and hasattr(self,'overview'):self.overview.resized()
        return result
    def keyPressEvent(self,event):
        key=event.key();bar=self.editor.verticalScrollBar()
        if key==Qt.Key.Key_Escape:self.overview.clear_hover();self.editor.setFocus()
        elif key==Qt.Key.Key_Home:bar.setValue(bar.minimum())
        elif key==Qt.Key.Key_End:bar.setValue(bar.maximum())
        elif key in (Qt.Key.Key_Up,Qt.Key.Key_Down,Qt.Key.Key_PageUp,Qt.Key.Key_PageDown):
            step=bar.pageStep() if key in (Qt.Key.Key_PageUp,Qt.Key.Key_PageDown) else max(1,bar.singleStep())
            bar.setValue(bar.value()+(-step if key in (Qt.Key.Key_Up,Qt.Key.Key_PageUp) else step))
        else:super().keyPressEvent(event);return
        event.accept()
    def refresh_theme(self):self.overview.make_image()
    def dispose(self):self.overview.dispose()


class Completion(QListWidget):
    chosen=Signal(dict)
    opened=Signal()
    def __init__(self,editor):
        super().__init__(editor);self.setWindowFlags(Qt.WindowType.Popup)
        self.editor=editor;self.setMinimumWidth(390);self.setMaximumHeight(260)
        self.itemActivated.connect(self.activate);self.itemClicked.connect(self.activate)
    def show_items(self,items):
        self.clear()
        for entry in items:
            item=QListWidgetItem(f"{entry['name']}    {entry.get('display_type',entry.get('type',''))}");item.setData(Qt.ItemDataRole.UserRole,entry)
            if not entry.get('enabled',True):item.setFlags(item.flags()&~Qt.ItemFlag.ItemIsEnabled)
            self.addItem(item)
        if not items:self.hide();return
        self.setCurrentRow(0);rect=self.editor.cursorRect();point=self.editor.viewport().mapToGlobal(rect.bottomLeft())
        screen=self.editor.screen().availableGeometry()
        self.resize(430,min(260,len(items)*30+8));self.move(min(point.x(),screen.right()-self.width()),min(point.y()+5,screen.bottom()-self.height()))
        self.show();self.setFocus()
    def activate(self,item):
        if not item.flags()&Qt.ItemFlag.ItemIsEnabled:return
        self.chosen.emit(item.data(Qt.ItemDataRole.UserRole));self.hide();self.editor.setFocus()
    def showEvent(self,event):
        self.opened.emit();super().showEvent(event)
    def keyPressEvent(self,event):
        if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Tab):
            if self.currentItem():self.activate(self.currentItem())
            event.accept()
        elif event.key()==Qt.Key.Key_Escape:self.hide();self.editor.setFocus()
        elif event.key() in (Qt.Key.Key_Up,Qt.Key.Key_Down,Qt.Key.Key_PageUp,Qt.Key.Key_PageDown):super().keyPressEvent(event)
        else:
            self.hide();self.editor.setFocus();self.editor.keyPressEvent(event)


class Editor(QPlainTextEdit):
    changed=Signal(object)
    analysisRequested=Signal(object,str)
    breakpointClicked=Signal(int,bool)
    breakpointsMoved=Signal(object)
    cursorChanged=Signal()
    navigationHistory=Signal(bool)
    completionOpened=Signal()
    insightActivated=Signal(int)
    def __init__(self,model=None,settings=None,motion=None,parent=None):
        super().__init__(parent)
        self.model=model or Document();self.settings=settings or {};self.motion=motion or Motion()
        self.snippet_session=None
        self.context_menu_handler=None
        self.context_selection_handler=None
        self._link_ranges={};self._link_revision=-1;self._definition_hover=None;self._definition_press=None
        self._search_ranges=[];self._map_search_ranges=[];self._map_search_spec=None;self._map_execution_line=0;self._git_revision=-1
        self.revision=0;self.git_markers={};self.diagnostics=[];self.breakpoints={};self.breakpoint_anchors=[];self.execution_line=0
        self.insight_badges={};self.insight_run_id=None;self.insight_revision=-1;self._insight_hitboxes=[]
        self._diagnostic_rows=[];self._diagnostic_lines=array('I');self._diagnostic_view=None
        self._mini_lines=DocumentLines(self.document());self._source_cache='';self._span_revision=-1
        self._focusFade=1.;self._diagnosticFade=1.;self._errorGlow=0.;self._error_line=0;self._focus_scope=None;self._braces={};self._extra_cursors=[]
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth if self.settings.get('wrap',False) else QPlainTextEdit.LineWrapMode.NoWrap)
        font=code_font(self.settings.get('font_family',''),self.settings.get('font_size',13))
        font.setStyleHint(QFont.StyleHint.Monospace);font.setFixedPitch(True);self.setFont(font)
        self.setTabStopDistance(QFontMetricsF(font).horizontalAdvance(' ')*self.settings.get('indent_width',4))
        self.gutter=Gutter(self);self.insight_lane=InsightLane(self);self.minimap=MiniMap(self)
        self.minimap.setVisible(bool(self.settings.get('minimap',True)))
        self.highlighter=Highlighter(self.document(),self.motion,self);self.completion=Completion(self)
        self.completion.chosen.connect(self.insert_completion)
        self.completion.opened.connect(self.completionOpened.emit)
        self.analysis_timer=QTimer(self);self.analysis_timer.setSingleShot(True);self.analysis_timer.setInterval(380)
        self.analysis_timer.timeout.connect(lambda:self.analysisRequested.emit(self,'diagnose'))
        self.setPlainText(self.model.text);self.document().setModified(self.model.dirty)
        initial_cursor=QTextCursor(self.document());initial_cursor.setPosition(qt_offset(self.model.text,self.model.cursor));self.setTextCursor(initial_cursor)
        self._source_cache=self.model.text;self.rebuild_braces()
        self.textChanged.connect(self._changed)
        self.cursorPositionChanged.connect(self._cursor)
        self.blockCountChanged.connect(self.update_margins)
        self.updateRequest.connect(self._update_requested)
        self.verticalScrollBar().valueChanged.connect(self._scroll_widgets)
        self.setMouseTracking(True);self.viewport().setMouseTracking(True)
        self.setObjectName('code_editor')
        theme_styles(self,lambda:f"QPlainTextEdit#code_editor {{background:{T('editor.background')};color:{T('editor.text')};selection-background-color:{T('editor.selection')};selection-color:{T('editor.selection_text')};}}")
        self.setAcceptDrops(False)
        self.update_margins();self._cursor()
        cursor=self.textCursor();cursor.setPosition(qt_offset(self.model.text,self.model.cursor));self.setTextCursor(cursor)
        from .living import EditorTrail
        self.fluid_trail=EditorTrail(self,'fluid_cursor')
        self.debug_trail=EditorTrail(self,'debug_journey')
        self.analysis_timer.start(100)
    def getFocusFade(self):return self._focusFade
    def setFocusFade(self,value):self._focusFade=value;self.update_selections();self.viewport().update()
    focusFade=Property(float,getFocusFade,setFocusFade)
    def getDiagnosticFade(self):return self._diagnosticFade
    def setDiagnosticFade(self,value):self._diagnosticFade=value;self.update_selections();self.gutter.update()
    diagnosticFade=Property(float,getDiagnosticFade,setDiagnosticFade)
    def getErrorGlow(self):return self._errorGlow
    def setErrorGlow(self,value):self._errorGlow=value;self.update_selections()
    errorGlow=Property(float,getErrorGlow,setErrorGlow)
    def pulse_error(self,line):
        self._error_line=max(1,int(line));self._errorGlow=1.
        self.motion.animate(self,b'errorGlow',0.,950);self.update_selections()
    def rebuild_braces(self):
        import tokenize
        self._braces={};stack=[];offsets=[0]
        source=self._source_cache
        if len(source)>300000:return
        for line in source.splitlines(True):offsets.append(offsets[-1]+len(line))
        for t in tokens(source):
            if t.type!=tokenize.OP or t.string not in ('(',')','[',']','{','}'):continue
            pos=offsets[t.start[0]-1]+t.start[1]
            if t.string in '([{':stack.append((t.string,pos))
            elif stack and stack[-1][0]=={')':'(',']':'[','}':'{'}[t.string]:
                _,left=stack.pop();self._braces[left]=pos;self._braces[pos]=left
    def scope_at_cursor(self):
        lines=self._mini_lines;number=self.textCursor().blockNumber()
        if not lines or number>=len(lines):return None
        width=self.settings.get('indent_width',4)
        current=lines[number];indent=len(current.expandtabs(width))-len(current.expandtabs(width).lstrip())
        start=None;level=0
        for n in range(number,max(-1,number-2000),-1):
            line=lines[n];strip=line.strip()
            if not strip or strip.startswith('#'):continue
            depth=len(line.expandtabs(width))-len(line.expandtabs(width).lstrip())
            if (n==number or depth<indent) and re.match(r'(?:async\s+)?(?:def|class|if|elif|else|for|while|try|except|finally|with|match|case)\b.*:\s*(?:#.*)?$',strip):
                start=n;level=depth;break
        if start is None:return None
        end=start
        for n in range(start+1,min(len(lines),start+6000)):
            if not lines[n].strip():continue
            depth=len(lines[n].expandtabs(width))-len(lines[n].expandtabs(width).lstrip())
            if depth<=level:break
            end=n
        return start+1,end+1
    def add_cursor(self,down):
        if not self._extra_cursors:self._extra_cursors=[QTextCursor(self.textCursor())]
        c=QTextCursor(self._extra_cursors[-1]);line=c.blockNumber()+(1 if down else -1)
        block=self.document().findBlockByNumber(line)
        if not block.isValid():return
        column=min(c.positionInBlock(),qt_offset(block.text(),len(block.text())))
        c.setPosition(block.position()+column)
        if all(x.position()!=c.position() for x in self._extra_cursors):self._extra_cursors.append(c)
        self.update_selections()
    def select_occurrences(self):
        c=self.textCursor()
        if not c.hasSelection():c.select(QTextCursor.SelectionType.WordUnderCursor)
        needle=c.selectedText()
        if not needle:return
        self._extra_cursors=[];found=QTextCursor(self.document())
        while len(self._extra_cursors)<500:
            found=self.document().find(needle,found)
            if found.isNull():break
            self._extra_cursors.append(QTextCursor(found))
        self.update_selections()
    def edit_cursors(self,text=None,delete=0):
        cursors=sorted(self._extra_cursors,key=lambda c:c.selectionStart(),reverse=True)
        edit=QTextCursor(self.document());edit.beginEditBlock()
        for c in cursors:
            if text is not None:c.insertText(text)
            elif c.hasSelection():c.removeSelectedText()
            elif delete<0:
                if not self.delete_indent(c):c.deletePreviousChar()
            elif delete>0:c.deleteChar()
        edit.endEditBlock()
        if cursors:self.setTextCursor(cursors[-1])
        self.update_selections()
    def delete_indent(self, cursor):
        if cursor.hasSelection():
            return False
        prefix = cursor.block().text()[:cursor.positionInBlock()]
        if not prefix or prefix.strip(' \t'):
            return False
        spaces = len(prefix) - len(prefix.rstrip(' '))
        width = self.settings.get('indent_width', 4)
        count = (spaces - 1) % width + 1 if spaces else 1
        cursor.setPosition(cursor.position() - count, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        return True
    def definition_at(self, position):
        from ..navigation import identifier_ranges
        if self._link_revision != self.revision:
            self._link_ranges = identifier_ranges(self.toPlainText()); self._link_revision = self.revision
        cursor = self.cursorForPosition(position.toPoint() if hasattr(position,'toPoint') else position)
        block = cursor.block(); text = block.text()
        # Hit-test the glyph rectangle as well: cursorForPosition clamps to the
        # nearest character when the mouse is in blank space after a line.
        for start, end, name in self._link_ranges.get(block.blockNumber()+1, []):
            a=QTextCursor(block);a.setPosition(block.position()+qt_offset(text,start))
            b=QTextCursor(block);b.setPosition(block.position()+qt_offset(text,end))
            ra,rb=self.cursorRect(a),self.cursorRect(b)
            # Wrapped identifiers spanning two visual rows are uncommon; let
            # Qt find the containing segment instead of underlining empty space.
            col=python_offset(text,cursor.positionInBlock())
            if start <= col <= end and ra.top() <= position.y() < rb.bottom()+1:
                x0=ra.left() if position.y() < ra.bottom()+1 else 0
                x1=rb.left() if position.y() >= rb.top() else self.viewport().width()
                if x0 <= position.x() < x1:
                    return (block.position()+qt_offset(text,start),block.position()+qt_offset(text,end),name)
        return None
    def set_definition_hover(self, target):
        if target == self._definition_hover:return
        self._definition_hover=target
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if target else Qt.CursorShape.IBeamCursor)
        self.update_selections()
    def mouseMoveEvent(self,event):
        ctrl=event.modifiers()==Qt.KeyboardModifier.ControlModifier
        self.set_definition_hover(self.definition_at(event.position()) if ctrl else None)
        if self._definition_press is not None:
            if (event.position()-self._definition_press[1]).manhattanLength()>6:
                self._definition_press=None
            event.accept();return
        super().mouseMoveEvent(event)
    def mousePressEvent(self,event):
        if event.button() in (Qt.MouseButton.BackButton,Qt.MouseButton.ForwardButton):
            self.navigationHistory.emit(event.button()==Qt.MouseButton.BackButton);event.accept();return
        self._extra_cursors=[]
        if event.button()==Qt.MouseButton.LeftButton and event.modifiers()==Qt.KeyboardModifier.ControlModifier:
            target=self.definition_at(event.position())
            if target:
                self._definition_press=(target,event.position(),self.revision)
                self.set_definition_hover(target);event.accept();return
        super().mousePressEvent(event)
    def contextMenuEvent(self,event):
        if self.context_menu_handler is not None:
            self.context_menu_handler(event.globalPos());event.accept();return
        super().contextMenuEvent(event)
    def mouseReleaseEvent(self,event):
        click=self._definition_press;self._definition_press=None
        if click is not None:
            if (event.button()==Qt.MouseButton.LeftButton and event.modifiers()==Qt.KeyboardModifier.ControlModifier
                and self.revision==click[2] and self.definition_at(event.position())==click[0]
                and (event.position()-click[1]).manhattanLength()<=6):
                cursor=QTextCursor(self.document());cursor.setPosition(click[0][0]);self.setTextCursor(cursor)
                self.analysisRequested.emit(self,'goto')
            event.accept();return
        super().mouseReleaseEvent(event)
        if self.context_selection_handler is not None:self.context_selection_handler()
    def leaveEvent(self,event):
        self.set_definition_hover(None);super().leaveEvent(event)
    def focusOutEvent(self,event):
        self.set_definition_hover(None);self._definition_press=None;self.minimap.overview.clear_hover();super().focusOutEvent(event)
    def keyReleaseEvent(self,event):
        if event.key()==Qt.Key.Key_Control:self.set_definition_hover(None)
        super().keyReleaseEvent(event)
    def anchor_breakpoints(self):
        self.breakpoint_anchors=[]
        for line,meta in self.breakpoints.items():
            block=self.document().findBlockByNumber(line-1)
            if block.isValid():self.breakpoint_anchors.append((QTextCursor(block),meta))
        self.minimap.overview.markers_changed()
    def gutter_width(self):return 33+self.fontMetrics().horizontalAdvance('9')*len(str(max(1,self.blockCount())))
    def _layout_side_widgets(self):
        r=self.contentsRect();map_width=84 if not self.minimap.isHidden() else 0
        self.gutter.setGeometry(QRect(r.left(),r.top(),self.gutter_width(),r.height()))
        if map_width:self.minimap.setGeometry(QRect(r.right()+1-map_width,r.top(),map_width,r.height()))
        if not self.insight_lane.isHidden():
            width=self.insight_lane.width()
            self.insight_lane.setGeometry(QRect(r.right()+1-map_width-width,r.top(),width,r.height()))
    def _scroll_widgets(self,*_):
        self.minimap.update();self.insight_lane.update()
    def update_margins(self,*_):
        lane=bool(self.insight_badges) and self.insight_revision==self.revision and self.settings.get('live_insights',True) and self.width()>=420
        lane_width=min(260,max(140,self.width()//3)) if lane else 0
        self.insight_lane.setFixedWidth(lane_width);self.insight_lane.setVisible(lane)
        self.setViewportMargins(self.gutter_width(),0,(86 if not self.minimap.isHidden() else 0)+lane_width,0)
        self._layout_side_widgets()
    def resizeEvent(self,event):
        super().resizeEvent(event)
        # Do not reserve a third of a narrow editor for a decorative minimap.
        insights=bool(self.insight_badges) and self.insight_revision==self.revision and self.settings.get('live_insights',True)
        visible=bool(self.settings.get('minimap',True)) and self.width()>=(640 if insights else 500)
        if self.minimap.isHidden()==visible:self.minimap.setVisible(visible);self.update_margins()
        self._layout_side_widgets()
    def _update_requested(self,rect,dy):
        if dy:self.gutter.scroll(0,dy)
        else:self.gutter.update(0,rect.y(),self.gutter.width(),rect.height())
        self.minimap.update();self.insight_lane.update()
    def _changed(self):
        # QSyntaxHighlighter emits textChanged for formatting, too. Only edits
        # advance the revision or clear diagnostics.
        source = self.toPlainText()
        if source == self._source_cache:
            return
        self._definition_hover=None;self._definition_press=None;self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
        self.revision+=1;self.model.text=source;self._source_cache=source
        self.highlighter.edited()
        self.diagnostics=[];self._diagnostic_rows=[];self._diagnostic_lines=array('I');self._diagnostic_view=None
        self._search_ranges=[];self._map_search_ranges=[];self._map_search_spec=None;self.rebuild_braces()
        self.insight_badges={};self.insight_run_id=None;self.insight_revision=-1;self._insight_hitboxes=[];self.update_margins()
        if self.breakpoint_anchors:
            moved={anchor.blockNumber()+1:meta for anchor,meta in self.breakpoint_anchors if not anchor.isNull()}
            if moved!=self.breakpoints:self.breakpoints=moved;self.breakpointsMoved.emit(self)
        self.minimap.overview.source_changed();self.analysis_timer.start();self._cursor();self.minimap.update();self.changed.emit(self)
    def _cursor(self):
        self.model.cursor=python_offset(self._source_cache,self.textCursor().position())
        scope=self.scope_at_cursor()
        if scope!=self._focus_scope:
            self._focus_scope=scope;self._focusFade=0.;self.motion.animate(self,b'focusFade',1.,160)
        self.update_selections();self.cursorChanged.emit();self.viewport().update();self.gutter.update()
        if hasattr(self,'fluid_trail'):self.fluid_trail.go()
    def line_column(self):
        cursor=self.textCursor();return cursor.blockNumber()+1,python_offset(cursor.block().text(),cursor.positionInBlock())
    def set_analysis(self,response):
        if response.get('revision')!=self.revision:return
        previous=self.diagnostics;self.diagnostics=response.get('items',[])
        self._diagnostic_rows=sorted(self.diagnostics,key=lambda item:item['line'])
        self._diagnostic_lines=array('I',(item['line'] for item in self._diagnostic_rows));self._diagnostic_view=None
        if self.diagnostics and self.diagnostics!=previous:
            self._diagnosticFade=0.;self.motion.animate(self,b'diagnosticFade',1.,170)
        self.highlighter.set_spans(response.get('spans',[]),self.toPlainText());self._span_revision=self.revision
        self.update_selections();self.gutter.update();self.minimap.overview.markers_changed()
    def _selection(self,line,color,full=True):
        block=self.document().findBlockByNumber(line-1)
        if not block.isValid():return None
        s=QTextEdit.ExtraSelection();s.cursor=QTextCursor(block);s.format.setBackground(QColor(color))
        if full:s.format.setProperty(QTextFormat.Property.FullWidthSelection,True)
        return s
    def set_search_ranges(self,ranges,*,search_spec=None):
        self._map_search_ranges=list(ranges)[:5000];self._search_ranges=self._map_search_ranges[:1000]
        self._map_search_spec=dict(search_spec) if type(search_spec) is dict else None
        self.update_selections();self.minimap.overview.markers_changed()
    def diagnostics_between(self,first,last,limit=None):
        start=bisect_left(self._diagnostic_lines,first);end=bisect_right(self._diagnostic_lines,last)
        if limit is not None:end=min(end,start+limit)
        return self._diagnostic_rows[start:end]
    def diagnostics_at(self,line):return self.diagnostics_between(line,line) if line else []
    def diagnostic_view_key(self):
        return (self.firstVisibleBlock().blockNumber(),self.verticalScrollBar().value(),self.viewport().width(),self.viewport().height())
    def update_selections(self):
        if self._map_execution_line!=self.execution_line:
            self._map_execution_line=self.execution_line;self.minimap.overview.markers_changed()
        selections=[];current=self.textCursor().blockNumber()+1
        if self.snippet_session is not None:selections.extend(self.snippet_session.selections())
        if self.settings.get('focus_block',True) and self._focus_scope:
            first,last=self._focus_scope;a=self.document().findBlockByNumber(first-1);b=self.document().findBlockByNumber(last-1)
            if a.isValid() and b.isValid():
                span=QTextEdit.ExtraSelection();span.cursor=QTextCursor(a);span.cursor.setPosition(b.position()+qt_offset(b.text(),len(b.text())),QTextCursor.MoveMode.KeepAnchor)
                color=theme_rgba('detail.4f82b2', round(13 * self._focusFade));span.format.setBackground(color);span.format.setProperty(QTextFormat.Property.FullWidthSelection,True);selections.append(span)
        s=self._selection(current,T('editor.line'))
        if s:selections.append(s)
        if self._error_line and self._errorGlow>.001:
            color=QColor(T('motion.ripple'));color.setAlpha(round(50*self._errorGlow*self.motion.strength()));s=self._selection(self._error_line,color)
            if s:selections.append(s)
        if self.execution_line:
            s=self._selection(self.execution_line,theme_rgba('debug.current',45))
            if s:selections.append(s)
        if getattr(self,'_trace_line',None):
            color=QColor(C['violet']);color.setAlpha(35);s=self._selection(self._trace_line,color)
            if s:selections.append(s)
        visible=[block.blockNumber()+1 for block,top,height in self.visible_blocks()]
        self._diagnostic_view=self.diagnostic_view_key();underlined=set()
        for issue in self.diagnostics_between(visible[0],visible[-1]) if visible else ():
            block=self.document().findBlockByNumber(issue['line']-1)
            if not block.isValid():continue
            s=QTextEdit.ExtraSelection();s.cursor=QTextCursor(block);text=block.text()
            start=min(len(text),issue.get('column',0));end=min(len(text),max(start+1,issue.get('end_column',start+1)))
            key=(issue['line'],start,end,issue['severity'])
            if key in underlined:continue
            underlined.add(key)
            s.cursor.setPosition(block.position()+qt_offset(text,start));s.cursor.setPosition(block.position()+qt_offset(text,end),QTextCursor.MoveMode.KeepAnchor)
            s.format.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
            color=QColor(T('error') if issue['severity']=='error' else C['amber'] if issue['severity']=='warning' else C['faint']);color.setAlpha(round(255*(.3+.7*self._diagnosticFade)));s.format.setUnderlineColor(color)
            selections.append(s)
        text=self._source_cache;position=python_offset(text,self.textCursor().position())
        candidate=position if position<len(text) and text[position] in '()[]{}' else position-1
        if candidate in self._braces:
            for n in (candidate,self._braces[candidate]):
                match=QTextEdit.ExtraSelection();match.cursor=QTextCursor(self.document());match.cursor.setPosition(qt_offset(text,n));match.cursor.movePosition(QTextCursor.MoveOperation.NextCharacter,QTextCursor.MoveMode.KeepAnchor)
                match.format.setBackground(QColor(T('detail.304b62')));match.format.setForeground(QColor(C['cyan']));selections.append(match)
        for c in self._extra_cursors:
            extra=QTextEdit.ExtraSelection();extra.cursor=QTextCursor(c)
            if not extra.cursor.hasSelection():extra.cursor.movePosition(QTextCursor.MoveOperation.NextCharacter,QTextCursor.MoveMode.KeepAnchor)
            extra.format.setBackground(theme_rgba('base.cyan', 95));selections.append(extra)
        for a,b in self._search_ranges:
            if b>=self.document().characterCount():continue
            match=QTextEdit.ExtraSelection();match.cursor=QTextCursor(self.document())
            match.cursor.setPosition(a);match.cursor.setPosition(b,QTextCursor.MoveMode.KeepAnchor)
            match.format.setBackground(theme_rgba('base.cyan', 45));match.format.setForeground(QColor(C['white']));selections.append(match)
        if self._definition_hover:
            start,end,_=self._definition_hover
            link=QTextEdit.ExtraSelection();link.cursor=QTextCursor(self.document())
            link.cursor.setPosition(start);link.cursor.setPosition(end,QTextCursor.MoveMode.KeepAnchor)
            link.format.setForeground(QColor(C['cyan']));link.format.setFontUnderline(True)
            selections.append(link)
        self.setExtraSelections(selections)
    def visible_blocks(self):
        block=self.firstVisibleBlock();top=self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        while block.isValid() and top<self.viewport().height():
            height=self.blockBoundingRect(block).height()
            if block.isVisible():yield block,top,height
            block=block.next();top+=height
    def line_at_y(self,y):
        for block,top,height in self.visible_blocks():
            if top<=y<top+height:return block.blockNumber()+1
        return None
    def set_git_markers(self,markers):
        self.git_markers={int(line):kind for line,kind in markers.items() if int(line)>0 and kind in ('added','modified','deleted')}
        self._git_revision=self.revision;self.gutter.update();self.minimap.overview.markers_changed()
    def set_insights(self,run_id,revision,badges):
        if revision!=self.revision:return False
        self.insight_run_id=run_id;self.insight_revision=revision
        self.insight_badges={row['line']:dict(row) for row in badges[:250] if type(row.get('line')) is int and row['line']>0}
        self._insight_hitboxes=[];self.update_margins();self.insight_lane.repaint();self.viewport().update();return True
    def clear_insights(self):
        self.insight_badges={};self.insight_run_id=None;self.insight_revision=-1;self._insight_hitboxes=[];self.update_margins();self.insight_lane.update();self.viewport().update()
    def paint_gutter(self,event):
        p=QPainter(self.gutter);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.fillRect(event.rect(),theme_rgba('detail.0e1725', 120))
        for block,top,height in self.visible_blocks():
            line=block.blockNumber()+1
            p.setPen(QColor(T('focus') if line==self.textCursor().blockNumber()+1 else T('editor.gutter')))
            p.drawText(QRectF(17,top,self.gutter.width()-25,height),Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter,str(line))
            if line in self.breakpoints:
                p.setPen(QPen(QColor(T('debug.breakpoint')),1));p.setBrush(QColor(T('debug.breakpoint')) if self.breakpoints[line].get('verified',True) else Qt.BrushStyle.NoBrush)
                p.drawEllipse(QRectF(6,top+(height-8)/2,8,8))
            kind=self.git_markers.get(line) if self.settings.get('git_gutter',True) else None
            if kind:
                color=T('git.'+kind)
                p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(color))
                if kind=='deleted':
                    from PySide6.QtGui import QPolygonF
                    x=self.gutter.width()-5
                    p.drawPolygon(QPolygonF([QPointF(x-3,top),QPointF(x+3,top),QPointF(x,top+4)]))
                else:p.drawRoundedRect(QRectF(self.gutter.width()-7,top+1,3,max(2,height-2)),1,1)
            if line==self.execution_line:
                p.setPen(QPen(QColor(T('debug.current')),2));p.drawLine(QPointF(2,top+height/2),QPointF(14,top+height/2))
        p.end()
    def paintEvent(self,event):
        if self._diagnostic_view!=self.diagnostic_view_key():self.update_selections()
        super().paintEvent(event)
        p=QPainter(self.viewport());p.setRenderHint(QPainter.RenderHint.Antialiasing)
        width=self.fontMetrics().horizontalAdvance(' ');origin=self.contentOffset().x()+self.document().documentMargin()
        current_indent=len(self.textCursor().block().text())-len(self.textCursor().block().text().lstrip())
        if self.settings.get('guides',True):
            for block,top,height in self.visible_blocks():
                indent=len(block.text())-len(block.text().lstrip(' '))
                for n in range(self.settings.get('indent_width',4),min(indent+1,120),self.settings.get('indent_width',4)):
                    p.setPen(QPen(QColor(T('detail.617a94') if n==current_indent else T('detail.253147')),1))
                    p.drawLine(QPointF(origin+n*width,top),QPointF(origin+n*width,top+height))
        if self.settings.get('focus_block',True) and current_indent:
            p.setPen(QPen(QColor(C['cyan']),1.3));r=self.cursorRect()
            p.drawLine(QPointF(origin+current_indent*width-3,r.top()+2),QPointF(origin+current_indent*width-3,r.bottom()-2))
        if self._extra_cursors:
            p.setPen(QPen(QColor(C['cyan']),1.5))
            for c in self._extra_cursors:
                r=self.cursorRect(c);p.drawLine(r.topLeft(),r.bottomLeft())
        p.end()
    def go_to(self,line,column=0):
        block=self.document().findBlockByNumber(max(0,line-1))
        if not block.isValid():return
        cursor=QTextCursor(block);cursor.setPosition(block.position()+qt_offset(block.text(),min(column,len(block.text()))));self.setTextCursor(cursor);self.centerCursor();self.setFocus()
        from .interactions import feedback
        feedback(self,'jump')

    def selected_lines(self):
        c=self.textCursor();start=c.selectionStart();end=c.selectionEnd()
        a=self.document().findBlock(start);b=self.document().findBlock(end)
        if end>start and end==b.position():b=b.previous()
        c.setPosition(a.position());c.setPosition(b.position()+len(b.text().encode('utf-16-le'))//2,QTextCursor.MoveMode.KeepAnchor)
        return c
    def transform_lines(self,fn):
        if self.isReadOnly():return
        c=self.selected_lines();text=c.selectedText().replace('\u2029','\n');c.beginEditBlock();c.insertText(fn(text));c.endEditBlock();self.setTextCursor(c)
    def duplicate(self):
        if self.isReadOnly():return
        c=self.selected_lines();text=c.selectedText().replace('\u2029','\n');c.setPosition(c.selectionEnd());c.beginEditBlock();c.insertText('\n'+text);c.endEditBlock();self.setTextCursor(c)
    def move_lines(self,up):
        if self.isReadOnly():return
        c=self.selected_lines();start=c.selectionStart();end=c.selectionEnd();text=c.selectedText().replace('\u2029','\n');first=self.document().findBlock(start);last=self.document().findBlock(end)
        neighbour=first.previous() if up else last.next()
        if not neighbour.isValid():return
        n=neighbour.text();c.beginEditBlock()
        if up:
            c.setPosition(neighbour.position());c.setPosition(end,QTextCursor.MoveMode.KeepAnchor);c.insertText(text+'\n'+n)
        else:
            c.setPosition(start);c.setPosition(neighbour.position()+qt_offset(n,len(n)),QTextCursor.MoveMode.KeepAnchor);c.insertText(n+'\n'+text)
        c.endEditBlock();self.setTextCursor(c)
    def insert_completion(self,item):
        if item.get('type')=='snippet':
            if self.isReadOnly() or item.get('revision')!=self.revision:return
            cursor=self.textCursor()
            if cursor.position()!=item.get('prefix_end') or cursor.hasSelection():return
            cursor.setPosition(item['prefix_start']);cursor.setPosition(item['prefix_end'],QTextCursor.MoveMode.KeepAnchor)
            self.insert_snippet(item['snippet'],cursor=cursor);return
        if not self.isReadOnly():self.textCursor().insertText(item.get('suffix',''))
    def end_snippet(self):
        if self.snippet_session is not None:self.snippet_session.finish()
    def setReadOnly(self,value):
        if value and getattr(self,'snippet_session',None) is not None:self.snippet_session.finish(sync=False)
        super().setReadOnly(value)
    def undo(self):
        self.end_snippet();super().undo()
    def redo(self):
        self.end_snippet();super().redo()
    def insert_snippet(self,value,*,cursor=None,wrap=False):
        if self.isReadOnly():return False
        self.end_snippet()
        from ..snippets import render,validate_snippet
        value=validate_snippet(value)
        explicit_prefix=cursor is not None
        cursor=QTextCursor(cursor or self.textCursor())
        if cursor.hasSelection() and not wrap and not explicit_prefix:return False
        if wrap:
            import textwrap
            body_id={'if':2,'for':3,'while':2,'with':3,'try':1}.get(value['id'])
            if body_id is None or not cursor.hasSelection():return False
            selected=cursor.selectedText().replace('\u2029','\n')
            first=self.document().findBlock(cursor.selectionStart())
            preceding=first.text()[:python_offset(first.text(),cursor.selectionStart()-first.position())]
            if preceding.strip():return False
            width=self.settings.get('indent_width',4)
            # Moving indentation through a multiline string would change its
            # value. Refuse that ambiguous edit before touching the document.
            import io,tokenize,token as token_types,ast
            if len(selected)>4096:return False
            try:
                for token in tokenize.generate_tokens(io.StringIO(preceding+selected).readline):
                    kind=token_types.tok_name.get(token.type,'')
                    if (token.type==tokenize.STRING or kind.endswith('STRING_MIDDLE')) and token.start[0]!=token.end[0]:return False
            except (tokenize.TokenError,IndentationError,SyntaxError):return False
            lines=[]
            for line in (preceding+selected).split('\n'):
                leading=re.match(r'[ \t]*',line)[0]
                lines.append(leading.expandtabs(width)+line[len(leading):])
            selected=textwrap.dedent('\n'.join(lines)).rstrip('\n')
            try:
                if not ast.parse(selected).body:return False
            except (SyntaxError,ValueError):return False
            normalized=[]
            for line in selected.split('\n'):
                leading=re.match(r' *',line)[0];levels,remainder=divmod(len(leading),width)
                normalized.append('\t'*levels+' '*remainder+line[len(leading):])
            selected='\n'.join(normalized)
            # Retain an existing first-line indent outside the replacement.
            if not preceding:
                leading=re.match(r'[ \t]*',first.text())[0]
                end=cursor.selectionEnd();cursor.setPosition(cursor.selectionStart()+qt_offset(leading,len(leading)))
                cursor.setPosition(end,QTextCursor.MoveMode.KeepAnchor)
            for field in value['placeholders']:
                if field['id']==body_id:field['default']=selected
        start=cursor.selectionStart()
        block=self.document().findBlock(start);prefix=block.text()[:python_offset(block.text(),start-block.position())]
        indent=re.match(r'[ \t]*',prefix)[0]
        rendered=render(value,indent=indent,indent_width=self.settings.get('indent_width',4))
        cursor.beginEditBlock();cursor.insertText(rendered.text);cursor.endEditBlock();self.setTextCursor(cursor)
        from .snippet_session import SnippetSession
        offsets=qt_offsets(rendered.text,[rendered.final]+[p for _,a,b in rendered.fields for p in (a,b)])
        fields=[(identity,start+offsets[a],start+offsets[b]) for identity,a,b in rendered.fields]
        self.snippet_session=SnippetSession(self,fields,start+offsets[rendered.final]);self.snippet_session.start()
        return True
    def keyPressEvent(self,event):
        ctrl=bool(event.modifiers()&Qt.KeyboardModifier.ControlModifier);shift=bool(event.modifiers()&Qt.KeyboardModifier.ShiftModifier);alt=bool(event.modifiers()&Qt.KeyboardModifier.AltModifier)
        key=event.key()
        if key==Qt.Key.Key_Escape:self.minimap.overview.clear_hover()
        if self.snippet_session is not None:
            if key in (Qt.Key.Key_Tab,Qt.Key.Key_Backtab) and not ctrl and not alt:
                self.snippet_session.move(shift or key==Qt.Key.Key_Backtab);return
            if key==Qt.Key.Key_Escape:self.end_snippet();return
            if ctrl and key in (Qt.Key.Key_Z,Qt.Key.Key_Y):self.end_snippet()
        if key==Qt.Key.Key_F12:self.end_snippet();self.analysisRequested.emit(self,'goto');return
        if self.isReadOnly():
            super().keyPressEvent(event);return
        if ctrl and alt and key in (Qt.Key.Key_Up,Qt.Key.Key_Down):self.end_snippet();self.add_cursor(key==Qt.Key.Key_Down);return
        if ctrl and shift and key==Qt.Key.Key_L:self.end_snippet();self.select_occurrences();return
        if key==Qt.Key.Key_Escape and self._extra_cursors:self._extra_cursors=[];self.update_selections();return
        if self._extra_cursors and not self.isReadOnly():
            if key==Qt.Key.Key_Backspace:self.edit_cursors(delete=-1);return
            if key==Qt.Key.Key_Delete:self.edit_cursors(delete=1);return
            if ctrl and key==Qt.Key.Key_V:
                from PySide6.QtWidgets import QApplication
                self.edit_cursors(text=QApplication.clipboard().text());return
            if not ctrl and not alt and event.text() and key not in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Tab,Qt.Key.Key_Backtab):self.edit_cursors(text=event.text());return
            if key in (Qt.Key.Key_Return,Qt.Key.Key_Enter):self.edit_cursors(text='\n');return
        if ctrl and key==Qt.Key.Key_Space:self.analysisRequested.emit(self,'complete');return
        if ctrl and key==Qt.Key.Key_D:self.end_snippet();self.duplicate();return
        if ctrl and key==Qt.Key.Key_Slash:self.end_snippet();self.transform_lines(comment_text);return
        if alt and key in (Qt.Key.Key_Up,Qt.Key.Key_Down):self.end_snippet();self.move_lines(key==Qt.Key.Key_Up);return
        if key==Qt.Key.Key_F12:self.analysisRequested.emit(self,'goto');return
        if key in (Qt.Key.Key_Tab,Qt.Key.Key_Backtab):
            unindent=shift or key==Qt.Key.Key_Backtab
            if self.textCursor().hasSelection() or unindent:self.transform_lines(lambda text:indent_text(text,unindent,self.settings.get('indent_width',4)))
            else:self.insertPlainText(' '*(self.settings.get('indent_width',4)-self.line_column()[1]%self.settings.get('indent_width',4)))
            return
        if key == Qt.Key.Key_Backspace and not (ctrl or shift or alt):
            cursor = self.textCursor()
            if self.delete_indent(cursor):
                self.setTextCursor(cursor)
                return
        if key in (Qt.Key.Key_Return,Qt.Key.Key_Enter) and not ctrl and not shift:
            cursor=self.textCursor();source=self.toPlainText();prefix=source[:python_offset(source,cursor.position())]
            indent=next_indent(prefix,self.settings.get('indent_width',4))
            cursor.beginEditBlock();cursor.insertText('\n'+indent);cursor.endEditBlock();self.setTextCursor(cursor);return
        super().keyPressEvent(event)
        if event.text()=='.':self.analysisRequested.emit(self,'complete')
        elif event.text()=='(':self.analysisRequested.emit(self,'signatures')
    def wheelEvent(self,event):
        if event.modifiers()&Qt.KeyboardModifier.ControlModifier:
            self.zoomIn(1 if event.angleDelta().y()>0 else -1);self.setTabStopDistance(self.fontMetrics().horizontalAdvance(' ')*self.settings.get('indent_width',4));event.accept();return
        if self.settings.get('smooth_scroll',True) and not self.motion.reduced and event.angleDelta().y():
            bar=self.verticalScrollBar();running=self.motion.active.get((id(bar),b'value'));base=running.endValue() if running else bar.value();target=max(bar.minimum(),min(bar.maximum(),int(base)-event.angleDelta().y()//30))
            self.motion.animate(bar,b'value',target,110);event.accept()
        else:super().wheelEvent(event)
