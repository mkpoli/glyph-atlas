<script>
  import Compare from '$views/Compare.svelte'
  import { useInspector } from '$lib/inspector.svelte.js'
  import { useSession } from '$lib/session.svelte.js'

  let { data } = $props()
  const inspector = useInspector()
  const session = useSession()
</script>

<Compare
  options={data.options}
  initialLeft={data.left}
  initialLeftError={data.leftError}
  initialRight={data.right}
  initialRightError={data.rightError}
  inspect={inspector.inspect.bind(inspector)}
  ink={session.state.ink}
  onink={value => session.setInk(value)}
/>
