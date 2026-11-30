using Furniture.Web.Data;
using Microsoft.EntityFrameworkCore.Infrastructure;
using Microsoft.EntityFrameworkCore.Migrations;

namespace Furniture.Web.Migrations;

[DbContext(typeof(FurnitureDbContext))]
[Migration("20261130154100_AlignAssemblyStart")]
public sealed class AlignAssemblyStart : Migration
{
    protected override void Up(MigrationBuilder migrationBuilder) =>
        SetPendingAssemblyStatus(migrationBuilder, "Assembly", "Delivery");

    protected override void Down(MigrationBuilder migrationBuilder) =>
        SetPendingAssemblyStatus(migrationBuilder, "Delivery", "Assembly");

    private static void SetPendingAssemblyStatus(MigrationBuilder migrationBuilder, string previous, string next) =>
        migrationBuilder.Sql($"""
            UPDATE "Orders" AS orders
            SET "Status" = '{next}'
            WHERE orders."Status" = '{previous}'
              AND EXISTS (
                  SELECT 1 FROM "OrderStages" AS stage
                  WHERE stage."OrderId" = orders."Id" AND stage."Type" = 'Delivery' AND stage."Status" = 'Completed'
              )
              AND EXISTS (
                  SELECT 1 FROM "OrderStages" AS stage
                  WHERE stage."OrderId" = orders."Id" AND stage."Type" = 'Assembly'
                    AND stage."StartedAt" IS NULL AND stage."Status" IN ('WaitingForAssignee', 'Assigned')
              );
            """);
}
