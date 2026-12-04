"""Validated, local-only visual configuration. No Qt imports or executable themes."""
from __future__ import annotations
import colorsys,copy,json,math,re
from pathlib import Path
CATALOG=json.loads((Path(__file__).with_name('color_catalog.json')).read_text(encoding='utf-8'))
TOKENS=CATALOG['tokens'];RAW=CATALOG['raw']
MAX_THEME_BYTES=128*1024
ANIMATION_NAMES={'Minimum':'Минимум','Balanced':'Сбалансировано','Ultra':'Ультра','Custom':'Пользовательский'}
PERFORMANCE_NAMES={'auto':'Автоматически','economy':'Экономный','balanced':'Сбалансированный','full':'Качество','custom':'Пользовательский'}
GLASS_CONTROLS={'window_tint':(40,100,76),'dialog_blur':(0,40,24)}

def glass_controls(settings):
 result={}
 for key,(low,high,default) in GLASS_CONTROLS.items():
  value=settings.get(key)
  result[key]=min(high,max(low,value)) if type(value) is int else default
 return result

# Only implemented runtime animation groups are exposed. Planned VE3-only effects
# are documented separately, not shown as working decorative switches.
EFFECTS={
 'project_tree':{'label':'Файлы проекта · появление и раскрытие','duration':260},
 'pane_switch':{'label':'Переключение правых панелей','duration':230},
 'syntax_bloom':{'label':'Syntax Bloom · мягкая окраска кода','duration':230},
 'fluid_cursor':{'label':'Fluid Cursor · акцент текущей строки','duration':150},
 'terminal_flow':{'label':'Terminal Flow · появление вывода','duration':180},
 'console_state':{'label':'Консоль · смена состояния','duration':400},
 'console_submit':{'label':'Консоль · отправка команды','duration':410},
 'console_output':{'label':'Консоль · сигнал нового вывода','duration':360},
 'terminal_state':{'label':'Терминал · запуск и завершение','duration':400},
 'terminal_output':{'label':'Терминал · сигнал нового вывода','duration':360},
 'terminal_cursor':{'label':'Терминал · отклик на Enter','duration':310},
 'trace_seek':{'label':'Time Travel · переход по шкале','duration':270},
 'trace_step':{'label':'Time Travel · акцент нового шага','duration':340},
 'trace_details':{'label':'Time Travel · раскрытие подробностей','duration':360},
 'trace_locals':{'label':'Time Travel · изменение переменных','duration':460},
 'console_morph':{'label':'Console Morph · консоль и терминал','duration':260},
 'execution_timeline':{'label':'Execution Timeline · линия выполнения','duration':1100},
 'microburst':{'label':'Microburst · итог выполнения','duration':520},
 'error_ripple':{'label':'Error Ripple · импульс ошибки','duration':950},
 'debug_journey':{'label':'Debug Journey · переход отладчика','duration':340},
 'buttons':{'label':'Кнопки: наведение и нажатие','duration':150},
 'surface_animations':{'label':'Раскрытие окон и меню','duration':220},
 'surface_close':{'label':'Закрытие меню и списков','duration':230},
 'dialog_close':{'label':'Закрытие справки и дополнительных окон','duration':290},
 'window_close':{'label':'Закрытие главного окна','duration':260},
 'panel_visibility':{'label':'Появление отдельных панелей','duration':230},
 'settings_page':{'label':'Переход между разделами настроек','duration':230},
 'help_topic':{'label':'Смена раздела справки','duration':210},
 'workspace_context':{'label':'Смена файла в строке пути','duration':300},
 'dock_navigation':{'label':'Индикатор боковой панели','duration':220},
 'session_status':{'label':'Смена состояния Python','duration':400},
 'welcome_enter':{'label':'Появление стартового экрана','duration':430},
 'welcome_recent':{'label':'Обновление последних проектов','duration':320},
 'palette_mode':{'label':'Смена режима палитры команд','duration':220},
 'palette_selection':{'label':'Выбор результата в палитре','duration':180},
 'palette_results':{'label':'Появление списка команд','duration':210},
 'search_replace':{'label':'Появление строки замены','duration':190},
 'search_match':{'label':'Переход к совпадению в коде','duration':360},
 'tab_animations':{'label':'Выбор и перестановка вкладок','duration':200},
 'tab_open':{'label':'Открытие вкладки файла','duration':210},
 'tab_close':{'label':'Закрытие вкладки файла','duration':280},
 'interaction_animations':{'label':'Фокус, списки и повседневные действия','duration':160},
 'aurora_enabled':{'label':'Световой след активной панели','duration':900},
 'smooth_scroll':{'label':'Плавная прокрутка','duration':170},
 'code_focus':{'label':'Подсветка блока кода','duration':180},
 'diagnostics':{'label':'Появление диагностики','duration':220},
 'execution':{'label':'Отклик выполнения','duration':720},
 'notifications':{'label':'Уведомления','duration':180},
 'docking':{'label':'Область закрепления панели','duration':180},
}
EASINGS={'OutCubic':'Плавно','OutQuint':'Мягкая остановка','InOutCubic':'Плавное начало и конец','Linear':'Равномерно'}

def theme_names(custom=None):
 from .qtui.presets import theme_names as builtins
 return builtins()+sorted((custom or {}).keys())

def validate_color(value,alpha=False):
 if not isinstance(value,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}'+(r'(?:[0-9a-fA-F]{2})?' if alpha else ''),value):raise ValueError('Нужен цвет #RRGGBB'+(' или #AARRGGBB' if alpha else ''))
 return value.upper()

def luminance(value):
 value=value[-6:];rgb=[int(value[i:i+2],16)/255 for i in (0,2,4)]
 rgb=[x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4 for x in rgb]
 return sum(x*w for x,w in zip(rgb,(.2126,.7152,.0722)))

def contrast(a,b):
 x,y=sorted((luminance(a),luminance(b)));return (y+.05)/(x+.05)

def color_profile(name='Expert Night',custom=None,system_light=False):
 from .qtui.presets import theme_preset
 custom=custom or {}
 if name in custom:return validate_tokens(custom[name])
 if name=='System':name='Classic Light' if system_light else 'Classic Dark'
 base=theme_preset(name);light='Light' in name
 result={key:info['default'] for key,info in TOKENS.items()}
 result.update({'base.'+key:value for key,value in base.items() if key!='description'})
 # Legacy shades are explicit tokens too, with a conservative neutral-light
 # mapping. Important foreground/syntax roles have separately authored colors.
 if name!='Expert Night':
  for key,info in TOKENS.items():
   if not key.startswith('detail.'):continue
   value=info['default'];r,g,b=[int(value[i:i+2],16)/255 for i in (1,3,5)];h,l,s=colorsys.rgb_to_hls(r,g,b)
   if light:
    if l<.36:
     rr,gg,bb=colorsys.hls_to_rgb(h,.91+min(.075,l*.2),min(.16,s*.28))
    else:
     rr,gg,bb=colorsys.hls_to_rgb(h,.30 if l>.65 else .45,min(.32,s))
    result[key]='#'+''.join(f'{round(x*255):02X}' for x in (rr,gg,bb))
   elif name in ('Midnight','Monochrome') and l<.5:
    rr,gg,bb=colorsys.hls_to_rgb(h,l*(.78 if name=='Midnight' else 1),s*(.15 if name=='Monochrome' else 1))
    result[key]='#'+''.join(f'{round(x*255):02X}' for x in (rr,gg,bb))
 roles={'editor.background':base['panel'],'editor.text':base['white'],'editor.selection':'#DCE7FB' if light else '#3A4764','editor.selection_text':base['white'],
 'editor.line':'#EAF2FF' if light else '#1D2D40','editor.gutter':base['faint'],
 'syntax.keyword':'#7442BA' if light else base['violet'],'syntax.string':'#23754B' if light else base['green'],
 'syntax.number':'#B03D70' if light else base['pink'],'syntax.comment':'#5C6B80' if light else '#8490AD',
 'syntax.builtin':'#006F98' if light else base['cyan'],'syntax.bracket':base['white'],
 'shell.background':base['panel'],'shell.text':base['white'],'shell.prompt':'#00688C' if light else base['cyan'],
 'shell.input':base['raised'],'shell.error':'#AF285E' if light else base['pink'],'terminal.background':base['panel'],'terminal.text':base['white'],
 'popup.background':base['raised'],'dialog.background':base['panel'],'tooltip.background':base['hover'],
 'focus':base['cyan'],'error':'#AC245E' if light else base['pink'],'debug.current':'#AA6A00' if light else base['amber'],
 'debug.breakpoint':base['pink'],'git.added':'#197950' if light else base['cyan'],'git.modified':base['violet'],'git.deleted':'#B8375B' if light else base['pink'],
 'motion.trail':base['cyan'],'motion.aurora_start':base['cyan'],'motion.aurora_end':base['pink'],'motion.timeline':base['cyan'],'motion.ripple':base['pink'],'motion.spark':base['cyan'],
 'button.fill':'#146A9C' if light else base['cyan'],'button.text':'#FFFFFF' if light else '#10212D','scroll.thumb':'#9BA9C5' if light else '#393F59','scroll.hover':base['violet'],
 'glass.tint':'#EEF3FF' if light else '#19293B','glass.highlight':'#FFFFFF' if light else '#D8F7FF','shadow':'#24000000' if light else '#80000000'}
 result.update({k:v for k,v in roles.items() if k in TOKENS})
 return result

def validate_tokens(values):
 if not isinstance(values,dict) or len(values)!=len(TOKENS) or set(values)!=set(TOKENS):raise ValueError('Тема должна содержать полный известный набор цветовых токенов.')
 return {k:validate_color(v,TOKENS[k]['alpha']) for k,v in values.items()}

def theme_json(name,tokens):
 if not isinstance(name,str) or not 1<=len(name.strip())<=80:raise ValueError('Название темы: от 1 до 80 символов.')
 return json.dumps({'schema_version':1,'kind':'ExpertIDLE.theme','name':name.strip(),'tokens':validate_tokens(tokens)},ensure_ascii=False,indent=2)

def parse_theme(raw):
 if not isinstance(raw,(str,bytes)) or len(raw if isinstance(raw,bytes) else raw.encode('utf-8'))>MAX_THEME_BYTES:raise ValueError('Файл темы слишком большой.')
 def pairs(items):
  result={}
  for k,v in items:
   if k in result:raise ValueError('Повторяющийся ключ темы: '+k)
   result[k]=v
  return result
 obj=json.loads(raw,object_pairs_hook=pairs)
 if not isinstance(obj,dict) or set(obj)!= {'schema_version','kind','name','tokens'} or obj['schema_version']!=1 or obj['kind']!='ExpertIDLE.theme':raise ValueError('Неподдерживаемый формат темы.')
 theme_json(obj['name'],obj['tokens'])
 return obj['name'].strip(),validate_tokens(obj['tokens'])

def animation_preset(name):
 if name not in ANIMATION_NAMES:name='Ultra'
 values={k:{'enabled':True,'duration':v['duration'],'easing':'OutCubic'} for k,v in EFFECTS.items()}
 values['tab_close']['easing']='InOutCubic'
 values['dialog_close']['easing']='InOutCubic'
 if name=='Minimum':
  for k,v in values.items():v.update(enabled=k in ('buttons','interaction_animations'),duration=90)
  values['window_close'].update(enabled=True,duration=180)
  values['tab_close'].update(enabled=True,duration=180)
  values['dialog_close'].update(enabled=True,duration=200)
  values['dock_navigation'].update(enabled=True,duration=130)
  values['palette_mode'].update(enabled=True,duration=140)
  values['search_match'].update(enabled=True,duration=175)
  values['console_submit'].update(enabled=True,duration=190)
  values['terminal_cursor'].update(enabled=True,duration=160)
  values['trace_seek'].update(enabled=True,duration=160)
 elif name=='Balanced':
  for k,v in values.items():v['duration']=min(240,v['duration'])
 return values

def validate_effects(values):
 if not isinstance(values,dict) or set(values)-set(EFFECTS):raise ValueError('Неизвестная группа анимаций.')
 result={}
 for k,value in values.items():
  if not isinstance(value,dict) or set(value)!={'enabled','duration','easing'}:raise ValueError('Неверные параметры анимации.')
  if type(value['enabled']) is not bool or type(value['duration']) is not int or not 0<=value['duration']<=1500 or value['easing'] not in EASINGS:raise ValueError('Недопустимая длительность или кривая анимации.')
  result[k]=dict(value)
 return result

def effects_for(data):
 base=animation_preset(data.get('animation_preset','Ultra'))
 try:base.update(validate_effects(data.get('animation_effects',{})))
 except ValueError:pass
 return base
