# packages/schema

The only place contracts are defined: JSON Schema for the story file frontmatter and the API. Pydantic models and TypeScript types are generated from here. Change a contract here first, then regenerate.

Must not: contain business logic. Generated models are never edited by hand.
