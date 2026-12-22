from database_service import get_academic_statistics

print("Testing database connection...")

statistics = get_academic_statistics()

if statistics:
    print("Database connected successfully!")
    print(statistics)
else:
    print("Unable to retrieve database statistics.")