
def gen_grants():
    print("-- Generated grants based on config tables")
    print("GRANT SELECT ON [System].[Control.Objects] TO [read_login];")
    print("SELECT 1;")

if __name__ == "__main__":
    gen_grants()
