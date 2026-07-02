CREATE TABLE {{params.tgt}} AS
SELECT account_id, SUM(balance) AS balance
FROM {{params.src}} GROUP BY account_id;
