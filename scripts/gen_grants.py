def gen_grants():
    print("-- Generated grants based on config tables")
    print("GRANT SELECT ON [System].[Control.Objects] TO [read_login];")
    print("GRANT SELECT ON [System].[Flow.State] TO [read_login];")
    print("GRANT SELECT ON [System].[Flow.Logic] TO [read_login];")
    print("GRANT SELECT ON [System].[Flow.History] TO [read_login];")
    print("GRANT INSERT, SELECT ON [System].[Flow.History] TO [write_login];")
    print("GRANT EXECUTE ON [System].[Utility.ResetID] TO [write_login];")
    print("SELECT 1;")


if __name__ == "__main__":
    gen_grants()
