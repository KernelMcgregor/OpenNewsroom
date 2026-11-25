# Fictional data

Everything in this folder is made up for the city-hall example. Each CSV is a table with an `id` column; `beat.yaml` maps entity kinds to tables (`event: votes`), so `data:votes/5521` is the committee vote cited in the example story.

Each entity has one `data_key`, so an event with several stages (the committee vote, then the full council vote) is modelled as one entity per stage. Blank cells, like the scheduled vote's tally, mean "no value yet" and are never cited.
