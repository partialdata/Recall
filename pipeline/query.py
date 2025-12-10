import duckdb

con = duckdb.connect("recalls.duckdb")
print(con.execute("show tables").fetchall())
print(con.execute("select status, count(*) c from pipeline_runs group by 1").fetchall())
print(con.execute("select title, recall_date from recalls order by recall_date desc nulls last limit 10").fetchall())
