# Release checklist

What ships in a release, who owns each step and how it is tagged.[^notes]
Run `av doc` on this file to read it as a page.

## Steps

Each step has one owner, and a step is done when its row says so.

| Step     | Owner | Done |
|----------|-------|:----:|
| Build    | Ana   | yes  |
| Publish  | Ben   | no   |
| Notes    | Cy    | no   |
| Announce | Dee   | no   |

Before the build starts:

- [x] Tests pass on the release branch
- [ ] Notes reviewed by a second person

## Tagging

Tag from the release branch, never from a feature branch:

```sh
git tag v1.2.0
git push origin v1.2.0
```

A tag is only a name, so it can move:

- Move a tag before it is published
  - Say so in the notes
- Cut a new version after it is published

> A release is done when its notes are public, not when the tag exists.

Earlier releases are listed at <https://example.com/releases>.

[^notes]: The notes are written from the pull requests merged since the last tag.
