// Use the same local-plan engine as 8775, without HTTP, a browser or an agent daemon.
// The Python entry point owns the per-user file lock. Existing shared plans use MCP.
import {readFileSync} from 'node:fs';
import {isDeepStrictEqual} from 'node:util';
import {LocalConfig} from './local-config.mjs';
import {presets} from './initial-plan.mjs';

try {
  const {op,args,folder,shortcut,voice} = JSON.parse(readFileSync(0, 'utf8'));
  const store = new LocalConfig(folder);
  let state=store.view();
  if (op==='setup' && !state.initialized) {
    if (state.revision!==0) throw Error('uninitialized');
    // This is a local plan, not a report that the button was programmed.
    const speak = voice ?? {toolId:'typeless',shortcut:shortcut||'',mode:'toggle',enabled:!!shortcut};
    const document={
      context:{device_id:'loo1-main',platform:'macos',profile_id:'global'},
      speak, profiles:{global:{name:'全局',keys:presets.defaults}},
      library:presets.library, catalog:presets.catalog
    };
    store.sync({document,expected_revision:0});
    if (!isDeepStrictEqual(document, new LocalConfig(folder).view().document)) {
      throw Error('initial readback failed');
    }
  } else if (op==='bind') store.bind(args);
  else if (op==='undo') store.undo(args);
  else if (!['status','setup'].includes(op)) throw Error('unknown action');
  // Read the persisted document through a new instance.
  process.stdout.write(JSON.stringify({ok:true,control:new LocalConfig(folder).view()}));
} catch(e) {
  process.stdout.write(JSON.stringify({ok:false,error:{code:e.code||'LOCAL_PLAN_UNAVAILABLE'}}));
}
