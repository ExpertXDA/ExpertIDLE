"""Lazy recorded-state algorithm visualizer; replay never executes code."""
from __future__ import annotations

import json
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QTreeWidget,QTreeWidgetItem

from .design import Button
from .theme_runtime import T,theme_styles


CONTAINERS=('list','tuple','dict','set','frozenset')


def node_text(node):
    kind=node.get('kind','object')
    if kind=='str':return repr(node.get('value','')[:100])+('…' if node.get('truncated') else '')
    if kind=='bytes':return 'bytes '+node.get('value','')[:80]+('…' if node.get('truncated') else '')
    if kind in ('int','float'):return node.get('value',str(node.get('bits',''))+' bits')
    if kind=='complex':return '('+', '.join(node.get('value',()))+')'
    if kind=='none':return 'None'
    if kind=='bool':return 'True' if node.get('value') else 'False'
    if kind=='object':return '<'+node.get('type','object')+' · снимок недоступен>'
    if kind=='reference':return '↩ #'+str(node.get('ref','?'))
    if kind=='omitted':return '… '+node.get('reason','limit')
    suffix=' · порядок не определён' if node.get('unordered') else ''
    return str(node.get('size',0))+' элементов'+suffix+(' · частично' if node.get('truncated') else '')


class AlgorithmVisualizer(QWidget):
    """At most 512 tree rows and three selected recorded variables."""
    def __init__(self,controller):
        super().__init__();self.controller=controller;self.current=None;self.pinned=None;self.run_id=None;self._rendering=False
        box=QVBoxLayout(self);box.setContentsMargins(8,8,8,8);box.setSpacing(7)
        title=QLabel('Реальные снимки trace · код повторно не выполняется');title.setWordWrap(True);title.setObjectName('subtitle');box.addWidget(title)
        toolbar=QHBoxLayout();self.mode=QComboBox();self.mode.addItems(['Коллекции','Стек вызовов','Изменения A → B']);self.mode.currentIndexChanged.connect(self.render);toolbar.addWidget(self.mode)
        for text,step in [('⏮',-10**9),('‹',-1),('›',1),('⏭',10**9)]:
            button=Button(text,small=True,motion=controller.window.motion);button.setAccessibleName({'⏮':'Первый снимок','‹':'Предыдущий снимок','›':'Следующий снимок','⏭':'Последний снимок'}[text]);button.clicked.connect(lambda checked=False,s=step:self.move(s));toolbar.addWidget(button)
        self.pin=Button('Зафиксировать A',small=True,tone='violet',motion=controller.window.motion);self.pin.clicked.connect(self.pin_current);toolbar.addWidget(self.pin);box.addLayout(toolbar)
        choices=QHBoxLayout();self.variables=[]
        for number in range(3):
            combo=QComboBox();combo.setAccessibleName('Переменная визуализации '+str(number+1));combo.currentIndexChanged.connect(self.render);choices.addWidget(combo,1);self.variables.append(combo)
        box.addLayout(choices)
        self.status=QLabel('Сначала запиши выполнение или открой .eidtrace.');self.status.setTextFormat(Qt.TextFormat.PlainText);self.status.setWordWrap(True);box.addWidget(self.status)
        self.tree=QTreeWidget();self.tree.setHeaderLabels(['Элемент','Значение','Тип / изменение']);self.tree.setColumnWidth(0,190);self.tree.setColumnWidth(1,290);self.tree.setAccessibleName('Записанные состояния алгоритма')
        theme_styles(self.tree,lambda:f'''QTreeWidget {{background:{T('base.panel')};color:{T('base.white')};border:1px solid {T('base.line')};border-radius:8px;}}
            QTreeWidget::item {{padding:3px 2px;}} QTreeWidget::item:selected {{background:{T('base.hover')};color:{T('base.white')};}}
            QHeaderView::section {{background:{T('base.raised')};color:{T('base.muted')};border:0;border-bottom:1px solid {T('base.line')};padding:5px;}}''')
        box.addWidget(self.tree,1)

    def clear(self):
        self.current=None;self.pinned=None;self.run_id=None;self.tree.clear();self.status.setText('История очищена.');self.pin.setText('Зафиксировать A')
        for combo in self.variables:combo.clear()

    def set_snapshot(self,run_id,index,event,stack):
        if self.run_id!=run_id:self.pinned=None;self.pin.setText('Зафиксировать A')
        self.run_id=run_id;self.current={'index':index,'event':event,'stack':stack};self._fill_variables();self.render()

    def _fill_variables(self):
        names=set(self.current['event']['locals']['values'])
        if self.pinned is not None:names.update(self.pinned['event']['locals']['values'])
        names=sorted(names)
        previous=[combo.currentData() for combo in self.variables];self._rendering=True
        for number,combo in enumerate(self.variables):
            combo.clear();combo.addItem('— переменная '+str(number+1)+' —',None)
            for name in names:combo.addItem(name,name)
            wanted=previous[number] if previous[number] in names else names[number] if number<len(names) else None
            combo.setCurrentIndex(max(0,combo.findData(wanted)))
        self._rendering=False

    def move(self,step):
        count=self.controller.model.count
        if not count:return
        current=self.current['index'] if self.current is not None else 0
        target=0 if step< -100000 else count-1 if step>100000 else max(0,min(count-1,current+step))
        self.controller.panel.select(target)

    def pin_current(self):
        if self.current is None:return
        self.pinned=self.current;self.pin.setText('A: шаг '+str(self.current['index']+1));self.mode.setCurrentIndex(2);self.render()

    def _selected(self):
        result=[]
        for combo in self.variables:
            name=combo.currentData()
            if name is not None and name not in result:result.append(name)
        return result

    def _add(self,parent,name,node,depth=0,counter=None):
        counter=counter if counter is not None else [0]
        if counter[0]>=512:return
        counter[0]+=1;kind=node.get('type',node.get('kind','object'));item=QTreeWidgetItem(parent,[str(name),node_text(node),kind])
        if depth>=5:return
        node_kind=node.get('kind');children=node.get('items',())
        for index,child in enumerate(children):
            if counter[0]>=512:break
            if node_kind=='dict':label=node_text(child[0]);child=child[1]
            else:label='['+str(index)+']'
            self._add(item,label,child,depth+1,counter)
        if node_kind in CONTAINERS:item.setExpanded(depth<2)

    @staticmethod
    def _same(left,right):
        return json.dumps(left,ensure_ascii=True,sort_keys=True,separators=(',',':'))==json.dumps(right,ensure_ascii=True,sort_keys=True,separators=(',',':'))

    def render(self,*_):
        if self._rendering:return
        self.tree.clear()
        if self.current is None:return
        event=self.current['event'];self.status.setText(f"Шаг {self.current['index']+1} · {event['path']}:{event['line']} · {event['function']} · {event['event']}")
        if self.mode.currentIndex()==1:
            for row in self.current['stack'][:64]:QTreeWidgetItem(self.tree,[row['function'],row['path']+':'+str(row['line']),'frame '+str(row['frame_id'])])
            return
        current=event['locals']['values'];names=self._selected()
        if self.mode.currentIndex()==2:
            if self.pinned is None:QTreeWidgetItem(self.tree,['Точка A','ещё не выбрана','']);return
            old=self.pinned['event']['locals']['values']
            counter=[0]
            for name in names or sorted(set(old)|set(current))[:128]:
                if counter[0]>=512:break
                before=old.get(name);after=current.get(name)
                change='создано' if before is None else 'удалено' if after is None else 'без изменений' if self._same(before,after) else 'изменено'
                root=QTreeWidgetItem(self.tree,[name,(node_text(before) if before is not None else 'ещё не создано')+'  →  '+(node_text(after) if after is not None else 'отсутствует'),change]);counter[0]+=1
                if after is not None and change!='без изменений':self._add(root,'B',after,1,counter)
            return
        counter=[0]
        for name in names:
            node=current.get(name)
            if node is None:QTreeWidgetItem(self.tree,[name,'ещё не создано','']);counter[0]+=1
            else:self._add(self.tree,name,node,counter=counter)
