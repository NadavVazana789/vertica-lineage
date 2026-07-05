INSERT INTO {{params.target}} SELECT id, ts FROM {{params.src}} WHERE ts > :date;
