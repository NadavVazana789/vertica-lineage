SELECT account_id, balance INTO {{params.tgt}}
FROM {{params.src}}
WHERE balance <> 0;
