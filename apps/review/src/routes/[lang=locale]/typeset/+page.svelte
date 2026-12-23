<script>
  import Typeset from '$views/Typeset.svelte'
  import { useInspector } from '$lib/inspector.svelte.js'
  import { useSession } from '$lib/session.svelte.js'

  let { data } = $props()
  const inspector = useInspector()
  const session = useSession()
</script>

<Typeset
  options={data.options}
  inspect={inspector.inspect.bind(inspector)}
  ink={session.state.ink}
  onink={value => session.setInk(value)}
/>
