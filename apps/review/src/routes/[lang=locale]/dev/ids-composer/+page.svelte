<script>
  import { page } from '$app/state'
  import IdsComposer from '$components/IdsComposer.svelte'
  let used = $state('')
</script>

<main class="dev-ids-composer">
  <IdsComposer start={page.url.searchParams.get('ids') ?? ''} onuse={sequence => used = sequence} />
  <output>{used}</output>
</main>

<style>
  .dev-ids-composer{max-width:640px;margin:24px auto;padding:0 16px;display:flex;flex-direction:column;gap:12px}
  output{font-size:24px;min-height:1.4em}
</style>
