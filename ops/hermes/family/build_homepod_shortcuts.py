"""Build private Apple Shortcuts on Iris using native Hermes Responses API.

No new voice server or agent runtime. Credentials never enter this repository.
Run the Apple signing command separately on Iris after generation.
"""
from pathlib import Path
import json
import os
import plistlib
import sqlite3
import uuid

os.umask(0o077)
home = Path.home()
private = home / '.config/freyja-os/homepod'
unsigned = private / 'unsigned'
unsigned.mkdir(mode=0o700, exist_ok=True)
connection = json.loads((private / 'connection.private.json').read_text())
destination = home / 'Desktop/Freyja HomePod Shortcuts'
destination.mkdir(mode=0o700, exist_ok=True)
app_info = plistlib.loads(Path('/System/Applications/Shortcuts.app/Contents/Info.plist').read_bytes())
db = sqlite3.connect('file:' + str(home / 'Library/Shortcuts/Shortcuts.sqlite') + '?mode=ro', uri=True)
row = db.execute('SELECT a.ZDATA FROM ZSHORTCUT s JOIN ZSHORTCUTACTIONS a '
                 'ON s.ZACTIONS=a.Z_PK WHERE s.ZNAME=?', ('Ask Freyja',)).fetchone()
if row:
    original = plistlib.loads(row[0])
    backup = private / 'Ask Freyja original actions.plist'
    if not backup.exists():
        backup.write_bytes(plistlib.dumps(original))

def uid():
    return str(uuid.uuid4()).upper()

def token_text(value):
    return {'WFSerializationType': 'WFTextTokenString', 'Value': {'string': value}}

def output(action_id, name):
    return {'WFSerializationType': 'WFTextTokenAttachment',
            'Value': {'Type': 'ActionOutput', 'OutputUUID': action_id, 'OutputName': name}}

def dynamic_text(action_id, name):
    return {'WFSerializationType': 'WFTextTokenString', 'Value': {
        'string': '\ufffc', 'attachmentsByRange': {'{0, 1}': {
            'Type': 'ActionOutput', 'OutputUUID': action_id, 'OutputName': name}}}}

def dictionary(values):
    items = []
    for key, value in values.items():
        items.append({'WFItemType': 0, 'WFKey': token_text(key),
                      'WFValue': token_text(value) if isinstance(value, str) else value})
    return {'WFSerializationType': 'WFDictionaryFieldValue',
            'Value': {'WFDictionaryFieldValueItems': items}}

def action(kind, **parameters):
    identity = uid()
    parameters['UUID'] = identity
    return {'WFWorkflowActionIdentifier': 'is.workflow.actions.' + kind,
            'WFWorkflowActionParameters': parameters}, identity

voice = ('You are answering through Siri on a HomePod. Reply with brief natural spoken '
         'sentences, no Markdown, URLs or tables. Usually use at most three sentences. '
         'Use your real tools when needed and report only confirmed results. '
         'Follow the same household action permissions as in chat.')
presets = {
    'Ask Freyja': None,
    'Freyja Morning Briefing': 'Give me a brief morning briefing for today using my calendar '
        'and Home Assistant state. Mention upcoming events and any notable home conditions. '
        'Read only; do not modify events, send messages or change devices. Keep it under 80 words.',
    'Freyja Home Status': 'Check current Home Assistant state and give me a short spoken '
        'household status update. Mention notable open doors or alerts if the available '
        'entities show them. Read only; do not control any device. Keep it under 60 words.',
}
manifest = []
for name, prompt in presets.items():
    actions = []
    if prompt is None:
        ask, ask_id = action('ask', WFAskActionPrompt='What would you like to ask Freyja?',
                             WFInputType='Text', WFAskActionAllowMultipleLines=False)
        actions.append(ask)
        prompt = dynamic_text(ask_id, 'Provided Input')
    download, download_id = action('downloadurl', WFURL=connection['url'],
        WFHTTPMethod='POST', WFHTTPBodyType='JSON',
        WFHTTPHeaders=dictionary({'Authorization': 'Bearer ' + connection['key'],
                                   'Content-Type': 'application/json'}),
        WFJSONValues=dictionary({'model': 'freyja', 'input': prompt,
                                  'instructions': voice, 'conversation': 'homepod-joe'}))
    actions.append(download)
    get_output, get_output_id = action('getvalueforkey',
        WFInput=output(download_id, 'Contents of URL'), WFDictionaryKey='output')
    actions.append(get_output)
    last, last_id = action('getitemfromlist', WFInput=output(get_output_id, 'Dictionary Value'),
                           WFItemSpecifier='Last Item')
    actions.append(last)
    content, content_id = action('getvalueforkey',
        WFInput=output(last_id, 'Item from List'), WFDictionaryKey='content')
    actions.append(content)
    first, first_id = action('getitemfromlist', WFInput=output(content_id, 'Dictionary Value'),
                             WFItemSpecifier='First Item')
    actions.append(first)
    text, text_id = action('getvalueforkey',
        WFInput=output(first_id, 'Item from List'), WFDictionaryKey='text')
    actions.append(text)
    speak, _ = action('speaktext', WFText=dynamic_text(text_id, 'Dictionary Value'),
                       WFSpeakTextWait=True)
    actions.append(speak)
    workflow = {
        'WFWorkflowName': name, 'WFWorkflowActions': actions,
        'WFWorkflowClientVersion': app_info['CFBundleVersion'],
        'WFWorkflowClientRelease': app_info['CFBundleShortVersionString'],
        'WFWorkflowMinimumClientVersion': 900,
        'WFWorkflowIcon': {'WFWorkflowIconStartColor': 4282601983, 'WFWorkflowIconGlyphNumber': 59464},
        'WFWorkflowTypes': [], 'WFWorkflowInputContentItemClasses': [],
        'WFWorkflowImportQuestions': [], 'WFQuickActionSurfaces': [],
        'WFWorkflowHasShortcutInputVariables': False,
    }
    path = unsigned / (name + '.shortcut')
    path.write_bytes(plistlib.dumps(workflow, fmt=plistlib.FMT_BINARY))
    manifest.append({'name': name, 'unsigned': str(path),
                     'signed': str(destination / (name + '.shortcut')), 'actions': len(actions)})
(private / 'manifest.json').write_text(json.dumps(manifest, indent=2))
print(json.dumps({'prepared': [item['name'] for item in manifest],
                  'directory': str(destination), 'credentials': 'Private files only; not public dashboard assets'}))
