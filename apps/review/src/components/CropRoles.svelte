<script>
  import { t } from '../lib/i18n.svelte.js'
  import { defaultRoles, roleGroups, toggleRole } from '../lib/cropRoles.js'

  let { counts = null, roles, offered = roleGroups, fallback = defaultRoles, onchange } = $props()
  const ticked = $derived(offered.filter(role => roles.includes(role)))
</script>

<div class="crop-roles" role="group" aria-label={t('cropRole.label')}>
  {#each offered as role (role)}
      <label data-role={role}>
        <input type="checkbox" disabled={ticked.length === 1 && ticked[0] === role} checked={roles.includes(role)} onchange={() => onchange(toggleRole(roles, role, offered, fallback))} />
        {t(`cropRole.${role}`)} {#if counts}<span>{counts[role]}</span>{/if}
      </label>
  {/each}
</div>

<style>
  .crop-roles{display:flex;flex-wrap:wrap;align-items:center;gap:4px 12px}
  label{display:inline-flex;gap:5px;align-items:center;min-height:30px;cursor:pointer;color:var(--ink);font-size:13px;white-space:nowrap}
  input{appearance:none;display:grid;place-items:center;margin:0;padding:0;min-height:0;min-width:0;border:2px solid var(--role-color);border-radius:3px;width:15px;height:15px;cursor:pointer}
  input:checked{background:var(--role-color)}
  input:checked::before{content:'';width:7px;height:4px;border:solid light-dark(white,#121416);border-width:0 0 2px 2px;transform:translateY(-1px) rotate(-45deg)}
  @media(forced-colors:active){input{appearance:auto}input:checked::before{content:none}}
  input:disabled{opacity:1;cursor:default}
  span{font-variant-numeric:tabular-nums;font-size:12px;color:var(--muted)}
</style>
