import { error } from '@sveltejs/kit'
import { getBlogPost } from '$lib/blog/posts.js'

export function load({ params }) {
  const post = getBlogPost(params.slug)
  if (!post) error(404, 'Post not found.')
  return { post }
}
