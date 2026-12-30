# Vertex Group

This file explains the vertex group JSON format used by MPFB's
["Vertex groups" panel](../ui/operations/vertexgroupops.md) under Operations.

## Purpose

A vertex group file records which vertices of a mesh belong to one named vertex group, so that the
group can be recreated on the same kind of mesh later — in the same .blend file or another one.
It is what the **Save group** button writes and the **Load group** button reads.

These are user files rather than shipped data. They live under the user config directory, in a
`vertex_groups` directory with one subdirectory per kind of object:

| Saved from | Subdirectory |
|---|---|
| The basemesh | `vertex_groups/hm08/` |
| Any other mesh | `vertex_groups/<uuid of the object>/` |

The file's base name, without `.json`, is the name the group gets when it is loaded. A mesh which
is not a basemesh and has no uuid cannot be saved from at all, since there would be no directory
for it.

## Not the weights format

This is deliberately **not** MPFB's [vertex weights format](weights.md), which the two are easy to
confuse. The weights format carries metadata fields and `[index, weight]` pairs for many groups at
once, and exists to skin a mesh to an armature. This format carries one group, no metadata and no
weights at all.

A group is saved whether or not its weights are all 1.0, but the weights themselves are dropped,
and every vertex gets weight 1.0 when the group is loaded again. MPFB reports a warning when it
drops a falloff this way. If weights matter, the weights format is the one to use.

## Structure

The whole file is a JSON array of zero-based vertex indices into the mesh, sorted ascending:

```json
[12, 13, 14, 927]
```

There is no enclosing object, no version field and no name — the name is the file name.

### Constraints

Written files always satisfy all of these, and the loader enforces them:

- The top level value is an array. Anything else is a malformed file.
- Every element is an integer. A float, a string, `true` or `null` makes the file malformed.
- Every element is zero or greater. A negative index makes the file malformed.
- The array is sorted ascending and holds no duplicates. The loader sorts and de-duplicates what it
  reads, so a hand written file which is unsorted or repeats an index still loads; it is only the
  writer which guarantees the order.

An empty array (`[]`) is structurally valid but has nothing to load, and the loader reports it as an
error rather than creating an empty group.

## No vertex count

The file records no vertex count, and nothing which identifies the mesh it came from beyond the
directory it sits in. Loading is guarded by a range check instead: an index at or beyond the vertex
count of the mesh being loaded onto is skipped, the rest are loaded, and the number skipped is
reported. If no index survives, nothing is created and an error says so.

For the basemesh this is enough, because its vertex list is a body prefix followed by a helper
tail — `body` is the contiguous range 0–13379, and `HelperGeometry` plus `JointCubes` cover
13380–19157 with no gaps. Deleting the helpers truncates the tail and leaves every body vertex at
its original index, so a body-only group saved on a full basemesh loads correctly onto a stripped
one. A group which did contain helper vertices has indices beyond the stripped mesh, which the
range check catches.

A stored vertex count would add nothing for that case, and would not catch an equal-count topology
change in any event.

## Reading and writing

Both sides live in `src/mpfb/ui/operations/vertexgroupops/vertexgroupio.py`:
`write_vertex_group_file()` and `read_vertex_group_file()`. The membership itself is read from the
mesh with `MeshService.find_vertices_in_vertex_group()` and written back with
`MeshService.create_vertex_group(..., nuke_existing_group=True)`.

## Related

- ["Vertex groups" panel](../ui/operations/vertexgroupops.md) — the UI which reads and writes these
  files
- [Vertex weights](weights.md) — the richer format, with metadata and `[index, weight]` pairs
- [Mesh metadata](mesh_metadata.md) — the shipped basemesh vertex group definitions, which are
  ranges rather than index arrays
