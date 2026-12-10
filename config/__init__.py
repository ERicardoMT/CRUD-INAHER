"""
Conector de MySQL (10-dic-2026, cPanel).

En las máquinas del equipo se usa mysqlclient (requirements.txt). En cPanel muchas veces no se puede
compilar, así que ahí se instala PyMySQL (requirements-cpanel.txt), que es Python puro, y se hace pasar
por mysqlclient. Django 5.2 pide mysqlclient 2.2.1 o más nuevo: PyMySQL dice ser esa versión.
"""
try:
    import MySQLdb  # noqa: F401  (mysqlclient)
except ImportError:
    try:
        import pymysql
    except ImportError:
        pass  # sin ninguno de los dos, Django avisa al arrancar
    else:
        pymysql.version_info = (2, 2, 1, "final", 0)
        pymysql.install_as_MySQLdb()
