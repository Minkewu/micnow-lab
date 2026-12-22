"""Narrow voice-tool adapters. No project flags, host dispatch or USB logic."""
import json
from pathlib import Path
import plistlib
import re

from host_inspection import read_regular, shortcut
from typeless_route import TYPELESS


def require(value, code):
    if not value:
        raise ValueError(code)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj)==len(pairs), 'duplicate_key')
    return obj


def parse(data):
    obj=json.loads(data, object_pairs_hook=unique)
    require(isinstance(obj,dict),'bad_settings')
    return obj


class VoiceApp:
    """Manual adapter for tools that expose only a user interface."""
    def __init__(self, key, title, bundle, filename=None, ime=False):
        self.key,self.title,self.bundle=key,title,bundle
        self.folder='Input Methods' if ime else 'Applications'
        self.filename=filename
        self.clients={bundle}

    def settings(self,home):
        return home/'Library/Application Support'/self.filename

    def info(self,home):
        root=Path('/Library') if self.folder=='Input Methods' else Path('/')
        app=self.title+'.app'
        for base in (root/self.folder, home/'Library/Input Methods' if self.folder=='Input Methods' else home/'Applications'):
            try:
                plist=plistlib.loads(read_regular(base/app/'Contents/Info.plist'))
                if plist.get('CFBundleIdentifier')==self.bundle:
                    version=plist.get('CFBundleShortVersionString','')
                    if re.fullmatch(r'[0-9]+(?:\.[0-9]+){1,4}',str(version)):
                        return version
            except (OSError,ValueError,plistlib.InvalidFileException,AttributeError):
                continue

    def detect(self,home,version,observed=None):
        report=dict(id=self.key,version=version,shortcut=None,mode=None,
                    source='unavailable',preference='unknown',can_select=False)
        if not version:
            report['source']='not_installed'
            return report
        if self.filename:
            try:
                self.describe(parse(read_regular(self.settings(home))),version,report)
                report['source']='preferences'
            except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError):
                report['source']='settings_unavailable'
        if observed is not None:
            key,mode=observed
            require(shortcut(key) and mode in ('hold','toggle','single'),'invalid_observation')
            require(report['shortcut'] in (None,key) and report['mode'] in (None,mode),'conflicting_observation')
            report.update(shortcut=key,mode=mode,source='explicit_observation')
        return report


class Typeless(VoiceApp):
    def __init__(self):
        super().__init__('typeless','Typeless','now.typeless.desktop','Typeless/app-settings.json')
        self.clients=TYPELESS

    def describe(self,doc,version,out):
        keys=doc.get('featureShortcutBindings',{}).get('dictationMode')
        if isinstance(keys,list) and len(keys)==1 and shortcut(keys[0]):
            out.update(shortcut=keys[0],mode='toggle',mode_source='preset')
        old=doc.get('selectedMicrophoneDevice') or {}
        devices=[m for m in doc.get('microphoneDevices',[]) if isinstance(m,dict)
                 and m.get('kind')=='audioinput' and m.get('label')=='USBAudio1.0']
        if len(devices)!=1:
            out['preference']='ambiguous_or_missing'
            return
        if old.get('deviceId')=='default':
            out['preference']='auto'
        elif old.get('label')=='USBAudio1.0':
            # 2.17.0 refreshed groupId on relaunch while deviceId was stable.
            # This only verifies preference identity. The trial checks the live HAL route.
            out['group_differs']=old.get('groupId')!=devices[0].get('groupId')
            out['preference']='matched' if old.get('deviceId') and old.get('deviceId')==devices[0].get('deviceId') else 'stale'
        else:
            out['preference']='custom'
        out['can_select']=version in ('2.16.0','2.17.0') and out['preference'] in ('auto','stale')

    def selection(self,doc):
        field='selectedMicrophoneDevice'
        old=doc[field]
        candidates=[m for m in doc['microphoneDevices'] if m.get('kind')=='audioinput'
                    and m.get('label')=='USBAudio1.0']
        require(len(candidates)==1,'ambiguous_choices')
        target=candidates[0]
        for m in (old,target):
            require(set(m)=={'kind','label','deviceId','groupId','description'} and
                    m['kind']=='audioinput' and all(isinstance(v,str) and len(v)<512 for v in m.values()),
                    'unsupported_schema')
        require((old['deviceId']=='default' or old['label']=='USBAudio1.0') and
                bool(target['deviceId']) and target['deviceId']!='default' and target['groupId'],
                'preserve_preference')
        return (field,),old,target


class Handy(VoiceApp):
    def __init__(self):
        super().__init__('handy','Handy','com.pais.handy','com.pais.handy/settings_store.json')

    def describe(self,doc,version,out):
        prefs=doc['settings']
        binding=prefs['bindings']['transcribe']
        require(binding['id']=='transcribe','wrong_action')
        modes={'toggle':'toggle','push_to_talk':'hold','hold_or_toggle':'toggle'}
        mode=modes.get(prefs.get('shortcut_activation'))
        aliases={'ctrl':'Control','alt':'Option','cmd':'Command','rightoption':'RightOption'}
        key='+'.join(aliases.get(t,t.title()) for t in binding['current_binding'].lower().split('+'))
        if mode and shortcut(key) and prefs.get('keyboard_implementation') not in ('none','None'):
            out.update(shortcut=key,mode=mode,mode_source='preferences',
                       activation=prefs['shortcut_activation'])
        mic=prefs['selected_microphone']
        out['preference']='matched' if mic=='USBAudio1.0' else 'auto' if mic is None else 'custom'
        if prefs.get('clamshell_microphone') or prefs.get('always_on_microphone'):
            out['preference']='alternate_or_always_on'
        out['can_select']=version=='0.10.3' and out['preference']=='auto'

    def selection(self,doc):
        require(doc['settings']['selected_microphone'] is None,'preserve_preference')
        return ('settings','selected_microphone'),None,'USBAudio1.0'


APPS={a.key:a for a in (
    Typeless(), Handy(),
    VoiceApp('wechat-input','WeType','com.tencent.inputmethod.wetype',ime=True),
    VoiceApp('doubao','DoubaoIme','com.bytedance.inputmethod.doubaoime',ime=True),
    VoiceApp('chatterfly','Chatterfly','com.tencent.inputmethod.chatterfly',ime=True),
)}


LABELS={'wechat-input':'微信输入法','doubao':'豆包输入法'}


def choices(found):
    return [{'id':key,'label':LABELS.get(key,app.title),
             'adapter':'preferences' if app.filename else 'observe'}
            for key,app in APPS.items() if key in found]


def input_id(value):
    # Names are exact, never use a list index or guess from free-form text.
    names={key:key for key in ('auto',*APPS)}
    names.update({item['label'].casefold():item['id'] for item in choices(APPS)})
    result=names.get(value.strip().casefold())
    require(result is not None,'unknown_input')
    return result


def choose(requested, existing, found):
    if requested!='auto':
        return requested
    if existing:
        return existing if existing in found else None
    if len(found)==1:
        return next(iter(found))
    return None
